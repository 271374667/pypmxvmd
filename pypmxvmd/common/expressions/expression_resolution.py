"""按已核验的目录、显式映射和降级策略绑定表情。"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from math import isfinite
from typing import Literal

from ..io.vmd_codec import VmdCodec
from ..models.vmd import VmdMorphFrame
from .expression_profile import (
    ExpressionDiagnostic,
    ExpressionError,
    ExpressionPreset,
    ExpressionProfile,
    MorphConflictPolicy,
    MorphOverflowPolicy,
    MorphPose,
)

ExpressionRule = Literal[
    "exact", "explicit", "alias", "approximate", "omitted", "unresolved"
]


@dataclass(frozen=True, slots=True)
class ExpressionTarget:
    """声明映射目标的原名与保留的强度比例。"""

    name: str
    scale: float = 1.0

    def __post_init__(self) -> None:
        """拒绝非法比例。"""
        if (
            type(self.scale) not in (int, float)
            or not isfinite(self.scale)
            or self.scale < 0
        ):
            raise ExpressionError(f"表情映射比例必须是非负有限值：{self.scale!r}")


@dataclass(frozen=True, slots=True)
class ExpressionMappingEntry:
    """记录人工核验的精确或近似对应，可一对多。"""

    source_name: str
    targets: tuple[ExpressionTarget, ...]
    evidence: str
    approximate: bool = False

    def __post_init__(self) -> None:
        """确保对应关系携带目标与核验依据。"""
        targets = tuple(self.targets)
        if not self.evidence.strip() or not targets:
            raise ExpressionError(f"映射 {self.source_name!r} 需要目标和核验依据")
        if len({target.name for target in targets}) != len(targets):
            raise ExpressionError(f"映射 {self.source_name!r} 重复指定同一目标")
        object.__setattr__(self, "targets", targets)


@dataclass(frozen=True, slots=True)
class ExpressionMapping:
    """将显式映射绑定至源和目标的目录指纹。"""

    source_fingerprint: str
    target_fingerprint: str
    entries: tuple[ExpressionMappingEntry, ...]
    source_sha256: str | None = None
    target_sha256: str | None = None

    def __post_init__(self) -> None:
        """快照化映射条目，拒绝重复来源规则。"""
        entries = tuple(self.entries)
        if len({entry.source_name for entry in entries}) != len(entries):
            raise ExpressionError("表情映射重复声明同一来源名称")
        object.__setattr__(self, "entries", entries)

    @classmethod
    def bind(
        cls,
        source: ExpressionProfile,
        target: ExpressionProfile,
        entries: Iterable[ExpressionMappingEntry],
    ) -> ExpressionMapping:
        """绑定目录及可用的 PMX 来源哈希。"""
        return cls(
            source.fingerprint,
            target.fingerprint,
            tuple(entries),
            source.source_sha256,
            target.source_sha256,
        )

    def check(
        self, source: ExpressionProfile | None, target: ExpressionProfile
    ) -> None:
        """拒绝过期或与指定模型不匹配的映射。"""
        if (
            source is None
            or self.source_fingerprint != source.fingerprint
            or self.target_fingerprint != target.fingerprint
            or (
                self.source_sha256 is not None
                and source.source_sha256 != self.source_sha256
            )
            or (
                self.target_sha256 is not None
                and target.source_sha256 != self.target_sha256
            )
        ):
            raise ExpressionError("表情映射与指定的源或目标目录快照不匹配")


@dataclass(frozen=True, slots=True)
class ExpressionFallbackPolicy:
    """选择是否接受已确认的近似、可选省略及同轨合并。"""

    allow_approximate: bool = False
    allow_optional_omission: bool = False
    on_conflict: MorphConflictPolicy = "error"
    overflow: MorphOverflowPolicy = "error"

    def __post_init__(self) -> None:
        """检查公开策略值。"""
        if self.on_conflict not in ("error", "replace", "max", "add"):
            raise ExpressionError(f"未知的表情冲突策略 {self.on_conflict!r}")
        if self.overflow not in ("error", "clamp"):
            raise ExpressionError(f"未知的表情溢出策略 {self.overflow!r}")


@dataclass(frozen=True, slots=True)
class ExpressionResolutionEntry:
    """说明单条来源控制的绑定、强度和证据。"""

    source_name: str
    source_weight: float
    rule: ExpressionRule
    targets: tuple[tuple[str, float], ...]
    evidence: str


@dataclass(frozen=True, slots=True)
class ExpressionResolution:
    """提供可审查的绑定报告及通过校验的姿态。"""

    target_fingerprint: str
    entries: tuple[ExpressionResolutionEntry, ...]
    conflicts: tuple[ExpressionDiagnostic, ...]
    pose: MorphPose | None
    target_sha256: str | None = None

    @property
    def publishable(self) -> bool:
        """说明所有必选成分与冲突是否已按策略解析。"""
        return self.pose is not None

    def require_pose(self, target: ExpressionProfile | None = None) -> MorphPose:
        """返回可发布姿态，并按需确认目标模型快照。"""
        if target is not None and (
            target.fingerprint != self.target_fingerprint
            or (
                self.target_sha256 is not None
                and target.source_sha256 != self.target_sha256
            )
        ):
            raise ExpressionError("表情绑定结果的目标目录已变化")
        if self.pose is None:
            failed = ", ".join(
                f"{entry.source_name}: {entry.evidence}"
                for entry in self.entries
                if entry.rule == "unresolved"
            )
            details = ", ".join(issue.detail for issue in self.conflicts)
            raise ExpressionError(f"表情姿态无法发布：{failed or details}")
        return self.pose

    @classmethod
    def resolve(
        cls,
        pose: MorphPose | ExpressionPreset,
        *,
        target: ExpressionProfile,
        source: ExpressionProfile | None = None,
        mapping: ExpressionMapping | None = None,
        policy: ExpressionFallbackPolicy | None = None,
    ) -> ExpressionResolution:
        """逐项绑定一个姿态并报告实际写出的目标。"""
        policy = policy or ExpressionFallbackPolicy()
        resolver = _ExpressionResolver(target, source, mapping, policy)
        weights = (
            pose.pose.weights if isinstance(pose, ExpressionPreset) else pose.weights
        )
        optional = pose.optional if isinstance(pose, ExpressionPreset) else frozenset()
        reports: list[ExpressionResolutionEntry] = []
        layers: list[MorphPose] = []
        conflicts: list[ExpressionDiagnostic] = []
        sources: dict[str, list[str]] = defaultdict(list)
        for name, weight in weights.items():
            rule, bindings, evidence = resolver.bind(name)
            if not bindings:
                if name in optional and policy.allow_optional_omission:
                    rule = "omitted"
                reports.append(
                    ExpressionResolutionEntry(name, weight, rule, (), evidence)
                )
                continue
            try:
                values = {
                    binding.name: resolver.weight(binding, weight)
                    for binding in bindings
                }
            except ExpressionError as exc:
                reports.append(
                    ExpressionResolutionEntry(name, weight, "unresolved", (), str(exc))
                )
                continue
            reports.append(
                ExpressionResolutionEntry(
                    name, weight, rule, tuple(values.items()), evidence
                )
            )
            layers.append(MorphPose(values))
            for bound_name in values:
                sources[bound_name].append(name)
        for bound_name, contributors in sources.items():
            if len(contributors) > 1:
                conflicts.append(
                    ExpressionDiagnostic(
                        "shared_target",
                        bound_name,
                        f"目标 {bound_name!r} 由 {contributors!r} 共同绑定，策略为 {policy.on_conflict}",
                    )
                )
        result: MorphPose | None = None
        if all(entry.rule != "unresolved" for entry in reports):
            try:
                result = ExpressionProfile.compose_morph_poses(
                    layers, on_conflict=policy.on_conflict, overflow=policy.overflow
                )
                overlap = resolver.reference_overlap(result)
                if overlap:
                    conflicts.extend(overlap)
                    result = None
            except ExpressionError as exc:
                conflicts.append(ExpressionDiagnostic("conflict", "", str(exc)))
        return cls(
            target.fingerprint,
            tuple(reports),
            tuple(conflicts),
            result,
            target.source_sha256,
        )

    @staticmethod
    def remap_tracks(
        frames: Iterable[VmdMorphFrame],
        *,
        target: ExpressionProfile,
        source: ExpressionProfile | None = None,
        mapping: ExpressionMapping | None = None,
        policy: ExpressionFallbackPolicy | None = None,
    ) -> tuple[VmdMorphFrame, ...]:
        """转换已有离散轨道，保留原帧、顺序及显式释放键。

        Note:
            先逐轨绑定一次。多个源轨道若汇入一个目标，须由调用方提供重采样语义。
        """
        resolver = _ExpressionResolver(
            target, source, mapping, policy or ExpressionFallbackPolicy()
        )
        bindings: dict[str, tuple[ExpressionTarget, ...]] = {}
        owners: dict[str, str] = {}
        result: list[VmdMorphFrame] = []
        seen: set[tuple[str, int]] = set()
        for frame in frames:
            name, number = frame.morph_name, frame.frame_number
            VmdCodec.validate_frame(number, context=f"morph {name!r}")
            if (name, number) in seen:
                raise ExpressionError(f"来源轨道 {name!r} 存在重复的第 {number} 帧")
            seen.add((name, number))
            if name not in bindings:
                _, targets, evidence = resolver.bind(name)
                if not targets:
                    raise ExpressionError(f"无法绑定轨道 {name!r}：{evidence}")
                for bound in targets:
                    if owners.setdefault(bound.name, name) != name:
                        raise ExpressionError(
                            f"多个来源轨道汇入 {bound.name!r}，需要显式重采样"
                        )
                bindings[name] = targets
            weight = MorphPose.validate_weight(frame.weight)
            result.extend(
                VmdMorphFrame(bound.name, number, resolver.weight(bound, weight))
                for bound in bindings[name]
            )
        active = MorphPose(
            {frame.morph_name: 1.0 for frame in result if frame.weight > 0}
        )
        overlap = resolver.reference_overlap(active)
        if overlap:
            raise ExpressionError(overlap[0].detail)
        return tuple(result)


class _ExpressionResolver:
    """在已知快照和策略上解析单轨绑定。"""

    def __init__(
        self,
        target: ExpressionProfile,
        source: ExpressionProfile | None,
        mapping: ExpressionMapping | None,
        policy: ExpressionFallbackPolicy,
    ) -> None:
        self._target: ExpressionProfile = target
        self._source: ExpressionProfile | None = source
        self._policy: ExpressionFallbackPolicy = policy
        self._mapping: dict[str, ExpressionMappingEntry] = {}
        if mapping is not None:
            mapping.check(source, target)
            self._mapping = {entry.source_name: entry for entry in mapping.entries}

    def bind(
        self, name: str
    ) -> tuple[ExpressionRule, tuple[ExpressionTarget, ...], str]:
        """按显式映射、精确原名、已核验别名和近似的顺序解析。"""
        entry = self._mapping.get(name)
        origin = () if self._source is None else self._source.exact(name)
        if self._source is not None and len(origin) != 1:
            return "unresolved", (), f"来源名称 {name!r} 有 {len(origin)} 个匹配"
        if entry is not None and not entry.approximate:
            return self._checked("explicit", entry.targets, entry.evidence)
        direct = self._target.exact(name)
        if direct:
            if (
                len(direct) == 1
                and origin
                and origin[0].morph_type != direct[0].morph_type
            ):
                return "unresolved", (), f"名称 {name!r} 相同但 Morph 类型不同"
            return self._checked(
                "exact",
                (ExpressionTarget(name),),
                f"{self._target.profile_id} 精确原名",
            )
        matched_aliases = self._aliases(name)
        if len(matched_aliases) > 1:
            return "unresolved", (), f"名称 {name!r} 存在多条已核验别名对应"
        if matched_aliases:
            (alias, target) = next(iter(matched_aliases))
            return self._checked(
                "alias", (ExpressionTarget(target),), f"已核验别名 {alias!r}"
            )
        if entry is not None and self._policy.allow_approximate:
            return self._checked("approximate", entry.targets, entry.evidence)
        return "unresolved", (), f"目标缺少 {name!r} 或未允许对应的近似"

    def _aliases(self, name: str) -> set[tuple[str, str]]:
        if self._source is None:
            return {
                (alias, target)
                for alias, target in self._target.aliases
                if alias == name
            }
        aliases = {alias for alias, origin in self._source.aliases if origin == name}
        matches = {
            (alias, target)
            for alias, target in self._target.aliases
            if alias in aliases
        }
        by_target = {target: alias for alias, target in sorted(matches)}
        return {(alias, target) for target, alias in by_target.items()}

    def _checked(
        self, rule: ExpressionRule, targets: tuple[ExpressionTarget, ...], evidence: str
    ) -> tuple[ExpressionRule, tuple[ExpressionTarget, ...], str]:
        for binding in targets:
            matches = self._target.exact(binding.name)
            if len(matches) != 1:
                return (
                    "unresolved",
                    (),
                    f"目标 {binding.name!r} 有 {len(matches)} 个匹配",
                )
            if error := matches[0].vmd_name_error:
                return "unresolved", (), error
        return rule, targets, evidence

    def weight(self, target: ExpressionTarget, weight: float) -> float:
        """按绑定比例应用调用方选定的溢出政策。"""
        value = weight * target.scale
        return MorphPose.validate_weight(
            min(1.0, value) if self._policy.overflow == "clamp" else value
        )

    def reference_overlap(self, pose: MorphPose) -> tuple[ExpressionDiagnostic, ...]:
        """找出直接控制和 Group 或 Flip 引用的重叠。"""
        by_index = {entry.index: entry for entry in self._target.entries}
        owners: dict[int, str] = {}
        issues: list[ExpressionDiagnostic] = []
        for name, weight in pose.weights.items():
            if weight == 0:
                continue
            entry = self._target.exact(name)[0]
            pending = [entry.index]
            visited: set[int] = set()
            while pending:
                index = pending.pop()
                if index in visited:
                    continue
                visited.add(index)
                first = owners.setdefault(index, name)
                if first != name:
                    shared_name = by_index[index].name_jp
                    issues.append(
                        ExpressionDiagnostic(
                            "reference_overlap",
                            shared_name,
                            f"{first!r} 与 {name!r} 共同作用于 {shared_name!r}",
                        )
                    )
                pending.extend(item.morph_index for item in by_index[index].references)
        return tuple(issues)
