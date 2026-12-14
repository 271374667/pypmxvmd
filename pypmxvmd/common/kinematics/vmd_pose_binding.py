"""绑定 VMD Bone、Morph 与 IK 轨道到 PMX 源索引。"""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field
from math import isfinite
from types import MappingProxyType
from typing import Literal

from ..io.vmd_codec import VmdCodec, VmdFormatError
from ..io.vmd_layout import VmdSection
from ..models.vmd import VmdMorphFrame
from ..vmd.vmd_document import VmdDocument
from ..vmd.vmd_frame_codec import VmdBoneKey, VmdFrameCodec, VmdIkKey
from ..vmd.vmd_sampler import VmdSampler
from ..vmd.vmd_track_operations import VmdSelection
from .pmx_morph_dependencies import PmxMorphDependencies
from .pmx_pose_evaluator import PmxPoseDiagnostic, PmxPoseInput, PmxTransform
from .pmx_skeleton import PmxKinematicsError, PmxSkeleton

_TrackKind = Literal["bone", "morph", "ik"]


@dataclass(frozen=True, slots=True)
class VmdPoseBindingOptions:
    """声明轨道别名及无显式 VMD IK 开关时的默认状态。"""

    bone_tracks: Mapping[str, int] = field(default_factory=dict)
    morph_tracks: Mapping[str, int] = field(default_factory=dict)
    ik_tracks: Mapping[str, int] = field(default_factory=dict)
    ik_default_enabled: bool = True
    ik_before_first: Literal["default", "first_key"] = "default"
    bone_curve: Literal["right", "left"] = field(default="right", kw_only=True)

    def __post_init__(self) -> None:
        """复制映射并拒绝无效轨道名称或索引。"""
        for field_name in ("bone_tracks", "morph_tracks", "ik_tracks"):
            source = getattr(self, field_name)
            copied: dict[str, int] = {}
            for name, index in source.items():
                if not isinstance(name, str) or not name or "\0" in name:
                    raise PmxKinematicsError(f"{field_name} 中的轨道名无效")
                if type(index) is not int or index < 0:
                    raise PmxKinematicsError(f"{field_name}[{name!r}] 索引无效")
                copied[name] = index
            object.__setattr__(self, field_name, MappingProxyType(copied))
        if type(self.ik_default_enabled) is not bool:
            raise PmxKinematicsError("ik_default_enabled 必须是 bool")
        if self.ik_before_first not in ("default", "first_key"):
            raise PmxKinematicsError("ik_before_first 必须是 default 或 first_key")
        if self.bone_curve not in ("right", "left"):
            raise PmxKinematicsError("bone_curve 必须是 right 或 left")


@dataclass(frozen=True, slots=True)
class VmdBindingDiagnostic:
    """描述轨道绑定、编码或重复记录问题。"""

    code: str
    section: VmdSection
    track_name: str | None
    candidate_indices: tuple[int, ...]
    message: str


@dataclass(frozen=True, slots=True)
class VmdBindingTrack:
    """保存单个 VMD 轨道的来源名称和绑定依据。"""

    section: VmdSection
    name: str
    raw_name_fields: tuple[bytes, ...]
    candidate_indices: tuple[int, ...]
    target_index: int | None
    reason: str


@dataclass(frozen=True, slots=True)
class VmdBindingReport:
    """保存绑定来源、成功映射和未处理轨道诊断。"""

    skeleton_fingerprint: str
    source_sha256: str
    bone_tracks: Mapping[str, int]
    morph_tracks: Mapping[str, int]
    ik_tracks: Mapping[str, int]
    unbound_bones: tuple[str, ...]
    unbound_morphs: tuple[str, ...]
    unbound_ik: tuple[str, ...]
    diagnostics: tuple[VmdBindingDiagnostic, ...]
    ik_default_enabled: bool
    ik_before_first: Literal["default", "first_key"]
    bone_curve: Literal["right", "left"]
    tracks: tuple[VmdBindingTrack, ...] = ()

    def __post_init__(self) -> None:
        """封存映射以避免绑定报告被外部调用方修改。"""
        for field_name in ("bone_tracks", "morph_tracks", "ik_tracks"):
            object.__setattr__(
                self, field_name, MappingProxyType(dict(getattr(self, field_name)))
            )


class VmdPoseBinding:
    """把只读 VMD 文档采样结果转换成骨架索引域的单帧输入。"""

    def __init__(
        self,
        skeleton: PmxSkeleton,
        document: VmdDocument,
        report: VmdBindingReport,
        bone_sampler: VmdSampler | None,
        morph_sampler: VmdSampler | None,
        ik_keys: tuple[VmdIkKey, ...],
    ) -> None:
        """绑定不可变骨架、VMD 来源快照、报告和分段采样器。"""
        self._skeleton = skeleton
        self._document = document
        self.report = report
        self._bone_sampler = bone_sampler
        self._morph_sampler = morph_sampler
        self._ik_timeline = _IkTimeline(ik_keys, report, skeleton.ik_order)
        self._pose_diagnostics = self._binding_diagnostics(skeleton, report)

    @classmethod
    def bind(
        cls,
        skeleton: PmxSkeleton,
        document: VmdDocument,
        *,
        options: VmdPoseBindingOptions | None = None,
    ) -> VmdPoseBinding:
        """为 VMD 轨道建立按 PMX 原索引的只读绑定。

        Args:
            skeleton: 编译完成的骨架结构快照。
            document: 保留来源字节和哈希的 VMD 文档。
            options: 可选显式轨道映射和 IK 默认状态。

        Returns:
            可采样并产生绑定报告的姿态绑定。

        Raises:
            PmxKinematicsError: 显式映射索引无效或 VMD 结构无法安全读取。
        """
        settings = options or VmdPoseBindingOptions()
        diagnostics: list[VmdBindingDiagnostic] = []
        bone_frames = cls._read_bones(document, diagnostics)
        morph_frames = cls._read_morphs(document, diagnostics)
        ik_frames = cls._read_ik(document, diagnostics)
        bone_names = tuple(sorted({frame.bone_name for frame in bone_frames}))
        morph_names = tuple(sorted({frame.morph_name for frame in morph_frames}))
        ik_names = tuple(
            sorted({item.bone_name for frame in ik_frames for item in frame.toggles})
        )

        bone_raw, bone_fields = cls._fixed_name_issues(
            document,
            VmdSection.BONE,
            VmdFrameCodec.bone.size,
            bone_names,
            bone_frames,
        )
        morph_raw, morph_fields = cls._fixed_name_issues(
            document,
            VmdSection.MORPH,
            VmdCodec.morph.size,
            morph_names,
            morph_frames,
        )
        ik_raw, ik_fields = cls._ik_name_issues(document) if ik_frames else ({}, {})
        bone_map = cls._map_tracks(
            skeleton,
            bone_names,
            settings.bone_tracks,
            "bone",
            VmdSection.BONE,
            bone_raw,
            diagnostics,
        )
        morph_map = cls._map_tracks(
            skeleton,
            morph_names,
            settings.morph_tracks,
            "morph",
            VmdSection.MORPH,
            morph_raw,
            diagnostics,
        )
        ik_map = cls._map_tracks(
            skeleton,
            ik_names,
            settings.ik_tracks,
            "ik",
            VmdSection.IK,
            ik_raw,
            diagnostics,
        )
        bone_map = cls._remove_competing_targets(bone_map, VmdSection.BONE, diagnostics)
        morph_map = cls._remove_competing_targets(
            morph_map, VmdSection.MORPH, diagnostics
        )
        ik_map = cls._remove_competing_targets(ik_map, VmdSection.IK, diagnostics)
        report = VmdBindingReport(
            skeleton.fingerprint,
            document.source_sha256,
            bone_map,
            morph_map,
            ik_map,
            tuple(name for name in bone_names if name not in bone_map),
            tuple(name for name in morph_names if name not in morph_map),
            tuple(name for name in ik_names if name not in ik_map),
            tuple(diagnostics),
            settings.ik_default_enabled,
            settings.ik_before_first,
            settings.bone_curve,
            tuple(
                track
                for section, fields, matched, explicit in (
                    (VmdSection.BONE, bone_fields, bone_map, settings.bone_tracks),
                    (VmdSection.MORPH, morph_fields, morph_map, settings.morph_tracks),
                    (VmdSection.IK, ik_fields, ik_map, settings.ik_tracks),
                )
                for track in cls._track_evidence(
                    section, fields, matched, explicit, diagnostics
                )
            ),
        )
        return cls(
            skeleton,
            document,
            report,
            cls._make_sampler(document, VmdSection.BONE, bone_map, settings.bone_curve),
            cls._make_sampler(document, VmdSection.MORPH, morph_map),
            ik_frames,
        )

    def sample(self, source_frame: float) -> PmxPoseInput:
        """采样指定 VMD 源帧并生成可交给姿态求值器的输入。

        Args:
            source_frame: VMD 原始帧坐标, 支持子帧数值。

        Returns:
            已绑定骨骼和 Morph 权重及显式 IK 状态的不可变姿态。

        Raises:
            PmxKinematicsError: 绑定已过期或轨道采样输入无效。
        """
        if self.report.skeleton_fingerprint != self._skeleton.fingerprint:
            raise PmxKinematicsError("VMD 绑定与骨架结构指纹不一致")
        if self.report.source_sha256 != self._document.source_sha256:
            raise PmxKinematicsError("VMD 绑定来源哈希已改变")
        if (
            type(source_frame) not in (int, float)
            or not isfinite(source_frame)
            or not 0 <= source_frame <= VmdCodec.max_frame
        ):
            raise PmxKinematicsError(f"VMD 采样时间无效: {source_frame!r}")
        output_frame = int(source_frame)
        bone_sample = (
            None
            if self._bone_sampler is None
            else self._bone_sampler.sample(source_frame, output_frame=output_frame)
        )
        morph_sample = (
            None
            if self._morph_sampler is None
            else self._morph_sampler.sample(source_frame, output_frame=output_frame)
        )
        bone_deltas = {
            self.report.bone_tracks[key.bone_name]: PmxTransform(
                key.position, key.rotation_xyzw
            )
            for key in (() if bone_sample is None else bone_sample.bones)
        }
        morph_weights = {
            self.report.morph_tracks[key.morph_name]: float(key.weight)
            for key in (() if morph_sample is None else morph_sample.morphs)
        }
        ik_enabled, sources, display_enabled = self._ik_timeline.sample(source_frame)
        return PmxPoseInput(
            bone_deltas=bone_deltas,
            morph_weights=morph_weights,
            ik_enabled=ik_enabled,
            skeleton_fingerprint=self._skeleton.fingerprint,
            source_sha256=self._document.source_sha256,
            display_enabled=display_enabled,
            ik_sources=sources,
            binding_diagnostics=self._pose_diagnostics,
        )

    @staticmethod
    def _binding_diagnostics(
        skeleton: PmxSkeleton, report: VmdBindingReport
    ) -> tuple[PmxPoseDiagnostic, ...]:
        """把已知的目标冲突投影到受影响的骨骼或链接。"""
        graph = PmxMorphDependencies(skeleton)
        issues: list[PmxPoseDiagnostic] = []
        for issue in report.diagnostics:
            code = f"vmd_{issue.code}"
            indices = issue.candidate_indices
            if issue.code == "section_decode_failed":
                if issue.section is VmdSection.MORPH:
                    indices = tuple(range(len(skeleton.morphs)))
                elif issue.section is VmdSection.IK:
                    indices = skeleton.ik_order
                else:
                    indices = tuple(range(len(skeleton.bones)))
            if issue.section is VmdSection.BONE:
                issues.extend(PmxPoseDiagnostic(code, (i,)) for i in indices)
            elif issue.section is VmdSection.MORPH:
                for index in indices:
                    issues.extend(
                        PmxPoseDiagnostic(code, (i,), morph_path=(index,))
                        for i in graph.query((index,)).affected_bones
                    )
            elif issue.section is VmdSection.IK:
                for index in indices:
                    issues.extend(
                        PmxPoseDiagnostic(code, (link.bone_index,), ik_controller=index)
                        for link in skeleton.bones[index].ik_links
                    )
        return tuple(dict.fromkeys(issues))

    @staticmethod
    def _read_bones(
        document: VmdDocument, diagnostics: list[VmdBindingDiagnostic]
    ) -> tuple[VmdBoneKey, ...]:
        try:
            return document.read_bone_frames()
        except VmdFormatError as exc:
            diagnostics.append(
                VmdBindingDiagnostic(
                    "section_decode_failed", VmdSection.BONE, None, (), str(exc)
                )
            )
            return ()

    @staticmethod
    def _read_morphs(
        document: VmdDocument, diagnostics: list[VmdBindingDiagnostic]
    ) -> tuple[VmdMorphFrame, ...]:
        try:
            return document.read_morph_frames()
        except VmdFormatError as exc:
            diagnostics.append(
                VmdBindingDiagnostic(
                    "section_decode_failed", VmdSection.MORPH, None, (), str(exc)
                )
            )
            return ()

    @staticmethod
    def _read_ik(
        document: VmdDocument, diagnostics: list[VmdBindingDiagnostic]
    ) -> tuple[VmdIkKey, ...]:
        try:
            keys = document.read_ik_frames()
        except VmdFormatError as exc:
            diagnostics.append(
                VmdBindingDiagnostic(
                    "section_decode_failed", VmdSection.IK, None, (), str(exc)
                )
            )
            return ()
        if len({key.frame_number for key in keys}) != len(keys):
            diagnostics.append(
                VmdBindingDiagnostic(
                    "duplicate_display_frame",
                    VmdSection.IK,
                    None,
                    (),
                    "显示时间线含重复帧。各 IK 轨道单独检查。",
                )
            )
        return keys

    @classmethod
    def _map_tracks(
        cls,
        skeleton: PmxSkeleton,
        names: tuple[str, ...],
        explicit: Mapping[str, int],
        kind: _TrackKind,
        section: VmdSection,
        raw_issues: Mapping[str, str],
        diagnostics: list[VmdBindingDiagnostic],
    ) -> dict[str, int]:
        result: dict[str, int] = {}
        known_names = set(names)
        diagnostics.extend(
            VmdBindingDiagnostic(
                "explicit_track_missing",
                section,
                explicit_name,
                (),
                "显式映射指定的 VMD 轨道不存在",
            )
            for explicit_name in explicit.keys() - known_names
        )
        for name in names:
            if kind == "bone":
                candidates = skeleton.name_indices(name)
            elif kind == "morph":
                candidates = skeleton.morph_name_indices(name)
            else:
                candidates = tuple(
                    bone.index
                    for bone in skeleton.bones
                    if bone.ik_target_index is not None and bone.name_jp == name
                )
            target = explicit.get(name)
            if target is not None:
                limit = len(skeleton.morphs) if kind == "morph" else len(skeleton.bones)
                if target >= limit:
                    raise PmxKinematicsError(
                        f"显式 {kind} 轨道 {name!r} 的索引 {target} 越界"
                    )
                if kind == "ik" and skeleton.bones[target].ik_target_index is None:
                    raise PmxKinematicsError(
                        f"显式 IK 轨道 {name!r} 未指向 IK 控制骨 {target}"
                    )
                candidates = (target,)
            if name in raw_issues:
                diagnostics.append(
                    VmdBindingDiagnostic(
                        raw_issues[name],
                        section,
                        name,
                        candidates,
                        "来源记录互相冲突。",
                    )
                )
                continue
            if not candidates:
                diagnostics.append(
                    VmdBindingDiagnostic(
                        "unbound_track", section, name, (), "没有唯一的 PMX 原名匹配"
                    )
                )
                continue
            if len(candidates) > 1:
                diagnostics.append(
                    VmdBindingDiagnostic(
                        "ambiguous_name",
                        section,
                        name,
                        candidates,
                        "PMX 原名对应多个索引; 可通过显式映射消歧",
                    )
                )
                continue
            target = candidates[0]
            try:
                VmdCodec.encode_name(
                    name,
                    20 if kind == "ik" else VmdCodec.track_name_width,
                    context=f"{section}.name",
                )
            except ValueError as exc:
                diagnostics.append(
                    VmdBindingDiagnostic(
                        "name_encoding_conflict", section, name, (target,), str(exc)
                    )
                )
                continue
            result[name] = target
        return result

    @staticmethod
    def _fixed_name_issues(
        document: VmdDocument,
        section: VmdSection,
        width: int,
        names: tuple[str, ...],
        decoded: tuple[VmdBoneKey, ...] | tuple[VmdMorphFrame, ...] | None = None,
    ) -> tuple[dict[str, str], dict[str, set[bytes]]]:
        if not names:
            return {}, {}
        info = document.section(section)
        if info.span is None:
            return {}, {}
        start, end = info.span
        offsets = range(start + VmdCodec.uint32.size, end, width)
        fields: dict[str, set[bytes]] = defaultdict(set)
        first_raw: dict[str, bytes] = {}
        seen_frames: dict[str, set[int]] = defaultdict(set)
        conflicts: set[str] = set()
        duplicates: set[str] = set()
        source = document.source_bytes
        can_reuse = decoded is not None and len(decoded) == len(offsets)

        def observe(name: str, frame: int, raw: bytes) -> None:
            fields[name].add(raw)
            trimmed = raw.partition(b"\0")[0]
            previous = first_raw.setdefault(name, trimmed)
            if previous != trimmed:
                conflicts.add(name)
            frames = seen_frames[name]
            if frame in frames:
                duplicates.add(name)
            else:
                frames.add(frame)

        if can_reuse and decoded is not None:
            for offset, key in zip(offsets, decoded, strict=True):
                raw = source[offset : offset + VmdCodec.track_name_width]
                if isinstance(key, VmdBoneKey):
                    observe(key.bone_name, key.frame_number, raw)
                else:
                    observe(key.morph_name, key.frame_number, raw)
        else:
            for offset in offsets:
                raw = source[offset : offset + VmdCodec.track_name_width]
                name = VmdCodec.decode_name(raw, context=f"{section}.name @ {offset}")
                frame = VmdCodec.read_count(source, offset + VmdCodec.track_name_width)
                observe(name, frame, raw)
        issues: dict[str, str] = {}
        for name in names:
            if name in duplicates:
                issues[name] = "duplicate_frame"
            if name in conflicts:
                issues[name] = "name_encoding_conflict"
        return issues, fields

    @staticmethod
    def _ik_name_issues(
        document: VmdDocument,
    ) -> tuple[dict[str, str], dict[str, set[bytes]]]:
        info = document.section(VmdSection.IK)
        if info.span is None:
            return {}, {}
        start, _ = info.span
        offset = start + VmdCodec.uint32.size
        raw_names: dict[str, bytes] = {}
        fields: dict[str, set[bytes]] = defaultdict(set)
        issues: dict[str, str] = {}
        seen: set[tuple[int, str]] = set()
        for _ in range(info.count):
            frame, _, count = VmdCodec.ik_header.unpack_from(
                document.source_bytes, offset
            )
            offset += VmdCodec.ik_header.size
            for _ in range(count):
                raw = document.source_bytes[offset : offset + VmdCodec.model_name_width]
                name = VmdCodec.decode_name(raw, context=f"ik.name @ {offset}")
                fields[name].add(raw)
                prior = raw_names.setdefault(name, raw.partition(b"\0")[0])
                if prior != raw.partition(b"\0")[0]:
                    issues[name] = "name_encoding_conflict"
                key = (frame, name)
                if key in seen:
                    issues[name] = "duplicate_frame"
                seen.add(key)
                offset += VmdCodec.ik_item_width
        return issues, fields

    @staticmethod
    def _track_evidence(
        section: VmdSection,
        fields: Mapping[str, set[bytes]],
        matched: Mapping[str, int],
        explicit: Mapping[str, int],
        diagnostics: list[VmdBindingDiagnostic],
    ) -> tuple[VmdBindingTrack, ...]:
        by_name = {
            issue.track_name: issue for issue in diagnostics if issue.section is section
        }
        result: list[VmdBindingTrack] = []
        for name, raw in sorted(fields.items()):
            target = matched.get(name)
            issue = by_name.get(name)
            if target is not None:
                reason = "explicit" if name in explicit else "original_name"
                candidates = (target,)
            elif issue is not None:
                reason, candidates = issue.code, issue.candidate_indices
            else:
                reason, candidates = "unbound_track", ()
            result.append(
                VmdBindingTrack(
                    section,
                    name,
                    tuple(sorted(raw)),
                    candidates,
                    target,
                    reason,
                )
            )
        return tuple(result)

    @staticmethod
    def _remove_competing_targets(
        tracks: dict[str, int],
        section: VmdSection,
        diagnostics: list[VmdBindingDiagnostic],
    ) -> dict[str, int]:
        targets: dict[int, list[str]] = defaultdict(list)
        for name, index in tracks.items():
            targets[index].append(name)
        result = dict(tracks)
        for index, names in targets.items():
            if len(names) < 2:
                continue
            for name in names:
                result.pop(name, None)
                diagnostics.append(
                    VmdBindingDiagnostic(
                        "competing_tracks",
                        section,
                        name,
                        (index,),
                        "多个 VMD 轨道指向同一 PMX 索引; 相关轨道均已阻断",
                    )
                )
        return result

    @staticmethod
    def _make_sampler(
        document: VmdDocument,
        section: VmdSection,
        tracks: Mapping[str, int],
        bone_curve: Literal["right", "left"] = "right",
    ) -> VmdSampler | None:
        names = tuple(tracks)
        if not names:
            return None
        return VmdSampler(
            document,
            selection=VmdSelection(sections=(section,), names=names),
            bone_curve=bone_curve,
        )


class _IkTimeline:
    """预编译独立的 IK 持值轨道及显示时间线。"""

    def __init__(
        self,
        keys: tuple[VmdIkKey, ...],
        report: VmdBindingReport,
        controllers: tuple[int, ...],
    ) -> None:
        self._report = report
        self._controllers = controllers
        times: dict[int, list[int]] = defaultdict(list)
        values: dict[int, list[bool]] = defaultdict(list)
        ordered = sorted(keys, key=lambda key: key.frame_number)
        self._display_times = tuple(key.frame_number for key in ordered)
        self._display = (
            tuple(bool(key.display) for key in ordered)
            if len(set(self._display_times)) == len(ordered)
            else ()
        )
        for key in ordered:
            for toggle in key.toggles:
                index = report.ik_tracks.get(toggle.bone_name)
                if index is None:
                    continue
                times[index].append(key.frame_number)
                values[index].append(bool(toggle.enabled))
        self._times = {index: tuple(row) for index, row in times.items()}
        self._values = {index: tuple(row) for index, row in values.items()}

    def sample(
        self, frame: float
    ) -> tuple[dict[int, bool], dict[int, str], bool | None]:
        """区分已生效键、首键前策略和无轨默认值。"""
        states = dict.fromkeys(self._controllers, self._report.ik_default_enabled)
        sources = dict.fromkeys(self._controllers, "vmd_no_track")
        for index, frames in self._times.items():
            key = bisect_right(frames, frame)
            if key:
                states[index] = self._values[index][key - 1]
                sources[index] = "vmd_key"
            elif self._report.ik_before_first == "first_key":
                states[index] = self._values[index][0]
                sources[index] = "vmd_first_key"
            else:
                sources[index] = "vmd_before_first"
        display = (
            self._display[max(0, bisect_right(self._display_times, frame) - 1)]
            if self._display
            else None
        )
        return states, sources, display
