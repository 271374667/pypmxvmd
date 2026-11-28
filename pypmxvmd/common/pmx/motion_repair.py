"""可审计的修复候选项与受保护的 PMX 应用操作。

本模块将确定性的诊断证据转换为可审计的试运行候选项。选择过程保持只读；
应用过程基于路径、具备事务性，且只能发布新的 PMX 输出，PMX/VMD 源保持不变。
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import struct
import tempfile
from collections import defaultdict, deque
from copy import deepcopy
from dataclasses import dataclass, fields, is_dataclass, replace
from pathlib import Path
from typing import Literal, Mapping, TypeAlias

from pypmxvmd.common.models.pmx import BoneFlags, PmxBone, PmxModel, PmxMorphItemGroup
from pypmxvmd.common.parsers.pmx_parser import PmxParser
from pypmxvmd.common.pmx.document import PmxDocument, find_semantic_mismatch
from pypmxvmd.common.pmx.editing import _encode_bone_record
from pypmxvmd.common.pmx.errors import (
    PmxPatchError,
    PmxPlanError,
    PmxPlanStaleError,
    PmxTransactionError,
    PmxValidationError,
)
from pypmxvmd.common.pmx.motion_diagnostics import (
    PmxIkChainDiagnostic,
    PmxMotionDiagnosticReport,
    PmxMotionSource,
)
from pypmxvmd.common.pmx.types import MorphType
from pypmxvmd.common.pmx.validator import validate_pmx_bone_section, validate_pmx_model

JsonScalar: TypeAlias = str | int | float | bool | None
JsonValue: TypeAlias = JsonScalar | list["JsonValue"] | dict[str, "JsonValue"]
RepairValue: TypeAlias = JsonScalar | tuple[JsonScalar, ...]
RepairCategory: TypeAlias = Literal["root_chain", "name_mapping", "leg_ik"]
RepairStatus: TypeAlias = Literal["proposed", "blocked", "unrepairable"]
RepairOperation: TypeAlias = Literal["add", "replace", "remove", "map"]
RepairConfidence: TypeAlias = Literal["none", "low", "medium", "high"]
RepairWriteMode: TypeAlias = Literal["canonical", "source-preserved-bone-section"]

SCHEMA_VERSION = "pypmxvmd-motion-repair-plan/v1"
SELECTION_SCHEMA_VERSION = "pypmxvmd-motion-repair-selection/v1"
APPLY_SCHEMA_VERSION = "pypmxvmd-motion-repair-apply-result/v1"
APPLY_REQUEST_SCHEMA_VERSION = "pypmxvmd-motion-repair-apply-request/v1"
ROOT_CHAIN_CANDIDATE_ID = "root-chain:standard-center-groove"

_BONE_PARENT_PATH = re.compile(r"^bones\[(\d+)\]\.parent_index$")
_BONE_DEFORM_LAYER_PATH = re.compile(r"^bones\[(\d+)\]\.deform_layer$")
_IK_LINK_PATH = re.compile(
    r"^bones\[(\d+)\]\.ik_links\[(\d+)\]\.(bone_index|limit_min|limit_max)$"
)
_BONE_REFERENCE = re.compile(r"^bones\[(\d+)\]$")


def _json_value(value: object) -> JsonValue:
    """将受支持的不可变修复值转换为确定性的 JSON 数据。"""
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
    raise TypeError(f"unsupported repair JSON value: {type(value).__name__}")


class _RepairValue:
    """为不可变的修复值提供确定性的 JSON 转换。"""

    def to_dict(self) -> dict[str, JsonValue]:
        """返回此值的 JSON 兼容表示。"""
        result = _json_value(self)
        if not isinstance(result, dict):
            raise TypeError("repair value must serialize to an object")
        return result


@dataclass(frozen=True, slots=True)
class PmxMotionRepairConfig(_RepairValue):
    """配置候选项推断所使用的标准根节点链形态。

    Attributes:
        center_name: center 控制项的精确 PMX/VMD 名称。
        groove_name: groove 控制项的精确 PMX 名称。
        global_parent_name: global parent 控制项的精确 PMX 名称。
        body_anchor_names: 用于定位身体根节点后代的有序名称。

    Note:
        这些名称仅用于定义候选项证据，绝不会创建别名。
    """

    center_name: str = "センター"
    groove_name: str = "グルーブ"
    global_parent_name: str = "全ての親"
    body_anchor_names: tuple[str, ...] = ("腰", "下半身", "上半身")

    def __post_init__(self) -> None:
        for field_name, value in (
            ("center_name", self.center_name),
            ("groove_name", self.groove_name),
            ("global_parent_name", self.global_parent_name),
        ):
            if not isinstance(value, str) or not value:
                raise ValueError(f"{field_name} must be a non-empty string")
        if not isinstance(self.body_anchor_names, tuple):
            raise ValueError("body_anchor_names must be a tuple")
        if not self.body_anchor_names or any(
            not isinstance(name, str) or not name for name in self.body_anchor_names
        ):
            raise ValueError("body_anchor_names must contain non-empty strings")
        if len(set(self.body_anchor_names)) != len(self.body_anchor_names):
            raise ValueError("body_anchor_names must not contain duplicates")


@dataclass(frozen=True, slots=True)
class PmxMotionRepairSourceGuard(_RepairValue):
    """通过记录的标识与哈希保护一个诊断源。"""

    file_format: Literal["pmx", "vmd"]
    origin: Literal["path", "memory"]
    path: str | None
    sha256: str | None


@dataclass(frozen=True, slots=True)
class PmxMotionRepairPrecondition(_RepairValue):
    """描述在未来应用之前必须仍然成立的字段值。"""

    field_path: str
    expected: RepairValue
    rationale: str


@dataclass(frozen=True, slots=True)
class PmxMotionRepairEdit(_RepairValue):
    """描述一项可由调用方编辑的试运行字段操作。"""

    operation: RepairOperation
    field_path: str
    before: RepairValue
    after: RepairValue
    rationale: str


@dataclass(frozen=True, slots=True)
class PmxMotionRepairEditOverride(_RepairValue):
    """按精确字段路径替换某个候选项编辑的 ``after`` 值。

    Attributes:
        field_path: 要替换的现有候选项编辑路径。
        after: 新的不可变 JSON 兼容字段值。
    """

    field_path: str
    after: RepairValue


@dataclass(frozen=True, slots=True)
class PmxMotionRepairEvidence(_RepairValue):
    """将候选项与诊断事实及其字段上下文关联起来。"""

    code: str
    field_path: str | None
    facts: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PmxMotionRepairCandidate(_RepairValue):
    """表示一个独立、不可变的试运行修复候选项。

    Attributes:
        candidate_id: 与列表顺序无关的稳定语义标识符。
        category: 根节点链、显式名称映射或足部 IK 候选项类别。
        status: 候选项处于已提出、被阻止，还是此处不可修复。
        confidence: 定性证据等级，不表示经过校准。
        source_guards: 诊断时记录的 PMX/VMD 标识与哈希。
        preconditions: 未来应用阶段所要求的现有字段事实。
        edits: 提议的、可由调用方编辑的字段操作；此处绝不应用。
        evidence: 支持或阻止该提议的诊断事实。
        dependencies: 必须与此候选项一同选定的候选项 ID。
        conflicts: 不得与此候选项一同应用的候选项 ID。
        blocked_reason: 仍需调用方提供的决策或证据。
        unrepairable_reason: 此协议无法安全形成修复的原因。

    Note:
        请使用 :func:`edit_pmx_motion_repair_candidate` 进行受保护的写时复制覆盖。
        候选项在显式选定之前绝不代表已获批准。
    """

    candidate_id: str
    category: RepairCategory
    status: RepairStatus
    confidence: RepairConfidence
    source_guards: tuple[PmxMotionRepairSourceGuard, ...]
    preconditions: tuple[PmxMotionRepairPrecondition, ...]
    edits: tuple[PmxMotionRepairEdit, ...]
    evidence: tuple[PmxMotionRepairEvidence, ...]
    dependencies: tuple[str, ...] = ()
    conflicts: tuple[str, ...] = ()
    blocked_reason: str | None = None
    unrepairable_reason: str | None = None

    def __post_init__(self) -> None:
        if not self.candidate_id:
            raise ValueError("candidate_id must not be empty")
        if self.confidence not in {"none", "low", "medium", "high"}:
            raise ValueError("confidence must be none, low, medium, or high")
        if self.status == "blocked" and not self.blocked_reason:
            raise ValueError("blocked candidates require blocked_reason")
        if self.status == "unrepairable" and not self.unrepairable_reason:
            raise ValueError("unrepairable candidates require unrepairable_reason")


@dataclass(frozen=True, slots=True)
class PmxMotionRepairPlan(_RepairValue):
    """为一份诊断报告收集确定性的只读候选项。

    Attributes:
        plan_id: 由内容派生的稳定标识，用于检查计划是否过期。
        diagnostic_schema_version: 源诊断报告的 schema。
        diagnostic_fingerprint: 源诊断报告的 SHA-256。
        model_source: 受诊断 PMX 源的标识。
        motion_source: 受诊断 VMD 源的标识。
        config: 此计划内嵌的精确推断名称。
        candidates: 按序排列的独立试运行候选项。
        dry_run: 生成的计划始终为 true。
        schema_version: 修复计划的 JSON schema 标识符。
    """

    plan_id: str
    diagnostic_schema_version: str
    diagnostic_fingerprint: str
    model_source: PmxMotionSource
    motion_source: PmxMotionSource
    config: PmxMotionRepairConfig
    candidates: tuple[PmxMotionRepairCandidate, ...]
    dry_run: bool = True
    schema_version: str = SCHEMA_VERSION


@dataclass(frozen=True, slots=True)
class PmxMotionRepairSelectionRequest(_RepairValue):
    """声明从某份精确试运行计划中选定的、经调用方编辑的候选项。

    Attributes:
        plan_id: 精确的源计划标识。
        diagnostic_fingerprint: 精确的源诊断指纹。
        selected_candidates: 显式选定的不可变候选项副本。
    """

    plan_id: str
    diagnostic_fingerprint: str
    selected_candidates: tuple[PmxMotionRepairCandidate, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.selected_candidates, tuple) or any(
            not isinstance(item, PmxMotionRepairCandidate)
            for item in self.selected_candidates
        ):
            raise TypeError(
                "selected_candidates must be a tuple of PmxMotionRepairCandidate"
            )


@dataclass(frozen=True, slots=True)
class PmxMotionRepairSelection(_RepairValue):
    """记录通过源校验、冲突校验与语义校验的候选项。

    Attributes:
        selection_id: 由内容派生的稳定选定标识。
        plan_id: 精确的源计划标识。
        diagnostic_fingerprint: 精确的源诊断指纹。
        source_guards: 为未来应用保留的 PMX/VMD 路径与哈希守卫。
        selected_candidates: 按源计划顺序排列的已验证候选项。
        schema_version: 选定结果的 JSON schema 标识符。
    """

    selection_id: str
    plan_id: str
    diagnostic_fingerprint: str
    source_guards: tuple[PmxMotionRepairSourceGuard, ...]
    selected_candidates: tuple[PmxMotionRepairCandidate, ...]
    schema_version: str = SELECTION_SCHEMA_VERSION

    @property
    def candidate_ids(self) -> tuple[str, ...]:
        """按确定性的请求顺序返回已选定的稳定 ID。"""
        return tuple(item.candidate_id for item in self.selected_candidates)


@dataclass(frozen=True, slots=True)
class PmxMotionRepairApplyRequest(_RepairValue):
    """将一份已验证的选定结果绑定到新的 PMX 输出路径。

    Attributes:
        selection_id: 精确的已验证选定标识。
        plan_id: 精确的源计划标识。
        diagnostic_fingerprint: 精确的源诊断指纹。
        output_path: 新的 ``.pmx`` 路径，必须尚不存在。
        schema_version: 应用请求的 JSON schema 标识符。
    """

    selection_id: str
    plan_id: str
    diagnostic_fingerprint: str
    output_path: str
    schema_version: str = APPLY_REQUEST_SCHEMA_VERSION

    def __post_init__(self) -> None:
        for field_name in (
            "selection_id",
            "plan_id",
            "diagnostic_fingerprint",
            "output_path",
        ):
            value = getattr(self, field_name)
            if not isinstance(value, str) or not value:
                raise ValueError(f"{field_name} must be a non-empty string")


@dataclass(frozen=True, slots=True)
class PmxMotionRepairAppliedEdit(_RepairValue):
    """记录由已选候选项产生的一项具体 PMX 字段变更。

    Attributes:
        candidate_id: 授权该变更的稳定候选项。
        operation: 产生该变更的候选项操作。
        planned_field_path: 来自试运行候选项的符号字段路径。
        output_field_path: 写入 PMX 中的具体字段路径。
        before: 应用前所需的值。
        after: 应用后的具体值。
    """

    candidate_id: str
    operation: RepairOperation
    planned_field_path: str
    output_field_path: str
    before: RepairValue
    after: RepairValue


@dataclass(frozen=True, slots=True)
class PmxMotionRepairNameMapping(_RepairValue):
    """暴露一项选定的运行时 VMD 到 PMX Bone 名称映射。

    Attributes:
        candidate_id: 稳定的映射候选项标识。
        motion_bone_name: 精确的 VMD Bone 轨道名称。
        model_bone_name: 调用方显式选定的 PMX Bone 名称。

    Note:
        该映射作为操作层数据返回，不会嵌入 PMX，且此协议绝不改写源 VMD。
    """

    candidate_id: str
    motion_bone_name: str
    model_bone_name: str


@dataclass(frozen=True, slots=True)
class PmxMotionRepairApplyResult(_RepairValue):
    """描述经过验证的 PMX 输出及其结构化变更。

    Attributes:
        selection_id: 授权该操作的精确选定标识。
        plan_id: 精确的源计划标识。
        diagnostic_fingerprint: 精确的诊断标识。
        selected_candidate_ids: 按计划顺序保留的候选项 ID。
        source_pmx_sha256: 未更改的源 PMX 快照的哈希。
        source_vmd_sha256: 未更改的源 VMD 快照的哈希。
        output_path: 新建 PMX 的解析后路径。
        output_sha256: 已验证输出字节的 SHA-256。
        output_size: 输出字节数。
        pmx_edits: 以事务方式应用的具体 PMX 字段变更。
        runtime_name_mappings: 在不写入 VMD 的情况下返回的显式映射。
        preserved_source_validation_issues: 在保留源的输出中逐字节保留的
            既有非 Bone 校验问题。
        write_mode: 规范模式或保留源 Bone 区段编码模式。
        strict_reparse: 精确的输出字节是否通过严格重解析。
        source_hashes_verified: 两个路径源哈希是否都已重新校验。
        schema_version: 应用结果的 JSON schema 标识符。
    """

    selection_id: str
    plan_id: str
    diagnostic_fingerprint: str
    selected_candidate_ids: tuple[str, ...]
    source_pmx_sha256: str
    source_vmd_sha256: str
    output_path: str
    output_sha256: str
    output_size: int
    pmx_edits: tuple[PmxMotionRepairAppliedEdit, ...]
    runtime_name_mappings: tuple[PmxMotionRepairNameMapping, ...]
    preserved_source_validation_issues: tuple[str, ...] = ()
    write_mode: RepairWriteMode = "canonical"
    strict_reparse: bool = True
    source_hashes_verified: bool = True
    schema_version: str = APPLY_SCHEMA_VERSION


def _source_guard(source: PmxMotionSource) -> PmxMotionRepairSourceGuard:
    return PmxMotionRepairSourceGuard(
        source.file_format,
        source.origin,
        source.path,
        source.sha256,
    )


def _source_guards(
    report: PmxMotionDiagnosticReport,
) -> tuple[PmxMotionRepairSourceGuard, ...]:
    return (_source_guard(report.model_source), _source_guard(report.motion_source))


def _load_model(
    value: PmxModel | str | Path,
    expected_source: PmxMotionSource,
) -> PmxModel:
    if isinstance(value, PmxModel):
        if expected_source.origin != "memory":
            raise ValueError(
                "a path-backed diagnostic requires the same path-backed PMX input"
            )
        model_name = value.header.name_jp or value.header.name_en
        if model_name != expected_source.name:
            raise ValueError("model name no longer matches the diagnostic report")
        return value
    path = Path(value).expanduser().resolve()
    raw = path.read_bytes()
    actual_hash = hashlib.sha256(raw).hexdigest()
    if expected_source.sha256 is None:
        raise ValueError("path model requires a path-backed diagnostic model source")
    if actual_hash != expected_source.sha256:
        raise ValueError("model source hash no longer matches the diagnostic report")
    if expected_source.path is not None and str(path) != expected_source.path:
        raise ValueError("model path does not match the diagnostic report")
    return PmxParser().parse_file(path, implementation="auto", strict_eof=True)


def _name_indices(model: PmxModel) -> dict[str, tuple[int, ...]]:
    grouped: dict[str, list[int]] = {}
    for index, bone in enumerate(model.bones):
        grouped.setdefault(bone.name_jp, []).append(index)
    return {name: tuple(indices) for name, indices in grouped.items()}


def _name_map_candidate_id(name: str) -> str:
    return f"name-map:{name}"


def _finding_evidence(
    report: PmxMotionDiagnosticReport,
    *codes: str,
) -> tuple[PmxMotionRepairEvidence, ...]:
    selected = []
    code_set = frozenset(codes)
    for finding in report.findings:
        if finding.code in code_set:
            selected.append(
                PmxMotionRepairEvidence(
                    finding.code,
                    finding.field_path,
                    finding.evidence or (finding.message,),
                )
            )
    return tuple(selected)


def _name_mapping_evidence(
    report: PmxMotionDiagnosticReport,
    name: str,
) -> tuple[PmxMotionRepairEvidence, ...]:
    codes = {
        "active_root_track_unmapped",
        "active_root_track_ambiguous",
        "active_motion_track_unmapped",
        "motion_track_ambiguous",
    }
    marker = f"[{name!r}]"
    return tuple(
        PmxMotionRepairEvidence(
            finding.code,
            finding.field_path,
            finding.evidence or (finding.message,),
        )
        for finding in report.findings
        if finding.code in codes
        and finding.field_path is not None
        and marker in finding.field_path
    )


def _first_body_anchor(
    model: PmxModel,
    names: Mapping[str, tuple[int, ...]],
    config: PmxMotionRepairConfig,
) -> tuple[int | None, str | None]:
    for name in config.body_anchor_names:
        indices = names.get(name, ())
        if len(indices) == 1:
            return indices[0], None
        if len(indices) > 1:
            return None, f"body anchor {name!r} is ambiguous"
    return None, "no configured body anchor has an exact PMX Bone match"


def _branch_below_parent(
    model: PmxModel,
    anchor_index: int,
    parent_index: int,
) -> int | None:
    current = anchor_index
    visited: set[int] = set()
    while current not in visited and 0 <= current < len(model.bones):
        visited.add(current)
        parent = model.bones[current].parent_index
        if parent == parent_index:
            return current
        current = parent
    return None


def _descendant_indices(model: PmxModel, parent_index: int) -> tuple[int, ...]:
    """按稳定的 Bone 索引顺序返回所有传递子代。"""
    children: dict[int, list[int]] = defaultdict(list)
    for index, bone in enumerate(model.bones):
        if 0 <= bone.parent_index < len(model.bones):
            children[bone.parent_index].append(index)
    queue: deque[int] = deque(children.get(parent_index, ()))
    visited: set[int] = set()
    while queue:
        index = queue.popleft()
        if index in visited:
            continue
        visited.add(index)
        queue.extend(children.get(index, ()))
    return tuple(sorted(visited))


def _blocked_root_candidate(
    report: PmxMotionDiagnosticReport,
    reason: str,
    *,
    center_name: str,
    unrepairable: bool = False,
) -> PmxMotionRepairCandidate:
    return PmxMotionRepairCandidate(
        ROOT_CHAIN_CANDIDATE_ID,
        "root_chain",
        "unrepairable" if unrepairable else "blocked",
        "none",
        _source_guards(report),
        (),
        (),
        _finding_evidence(
            report,
            "active_root_track_unmapped",
            "active_root_track_ambiguous",
            "root_track_not_connected_to_body_anchor",
        ),
        conflicts=(_name_map_candidate_id(center_name),),
        blocked_reason=None if unrepairable else reason,
        unrepairable_reason=reason if unrepairable else None,
    )


def _root_chain_candidate(
    model: PmxModel,
    report: PmxMotionDiagnosticReport,
    config: PmxMotionRepairConfig,
) -> PmxMotionRepairCandidate | None:
    active = frozenset(report.root_motion.active_track_names)
    unmapped = frozenset(report.root_motion.unmapped_active_track_names)
    if config.center_name not in active:
        return None
    if config.center_name not in unmapped:
        if report.root_motion.body_root_motion_mapped:
            return None
        return _blocked_root_candidate(
            report,
            "an existing center Bone is disconnected; this protocol does not infer "
            "which existing subtree may be reparented",
            center_name=config.center_name,
            unrepairable=True,
        )

    names = _name_indices(model)
    center_indices = names.get(config.center_name, ())
    groove_indices = names.get(config.groove_name, ())
    parent_indices = names.get(config.global_parent_name, ())
    if center_indices:
        return _blocked_root_candidate(
            report,
            f"center Bone {config.center_name!r} is ambiguous or not exactly mapped",
            center_name=config.center_name,
        )
    if groove_indices:
        return _blocked_root_candidate(
            report,
            "an existing groove Bone requires an explicit caller decision",
            center_name=config.center_name,
        )
    if len(parent_indices) != 1:
        return _blocked_root_candidate(
            report,
            f"global parent {config.global_parent_name!r} must match exactly one Bone",
            center_name=config.center_name,
        )
    anchor_index, anchor_error = _first_body_anchor(model, names, config)
    if anchor_index is None:
        return _blocked_root_candidate(
            report,
            anchor_error or "body anchor is missing",
            center_name=config.center_name,
        )
    parent_index = parent_indices[0]
    branch_index = _branch_below_parent(model, anchor_index, parent_index)
    if branch_index is None:
        return _blocked_root_candidate(
            report,
            "the selected body anchor is not a descendant of the global parent",
            center_name=config.center_name,
        )

    anchor = model.bones[anchor_index]
    branch = model.bones[branch_index]
    parent = model.bones[parent_index]
    descendants = _descendant_indices(model, parent_index)
    if branch_index not in descendants:
        return _blocked_root_candidate(
            report,
            "the body branch is missing from the global-parent descendants",
            center_name=config.center_name,
        )
    minimum_layer = min(model.bones[index].deform_layer for index in descendants)
    layer_offset = max(1, parent.deform_layer + 1 - minimum_layer)
    if any(
        model.bones[index].deform_layer > 2**31 - 1 - layer_offset
        for index in descendants
    ):
        return _blocked_root_candidate(
            report,
            "global-parent descendants cannot be shifted without deform-layer overflow",
            center_name=config.center_name,
        )
    position = tuple(float(value) for value in anchor.position)
    flags = ("rotateable", "translateable", "visible", "enabled")
    center_path = f"bones[add:{config.center_name}]"
    groove_path = f"bones[add:{config.groove_name}]"
    preconditions = (
        PmxMotionRepairPrecondition(
            f"bones[name_jp={config.center_name!r}]",
            (),
            "the center name must remain absent",
        ),
        PmxMotionRepairPrecondition(
            f"bones[name_jp={config.groove_name!r}]",
            (),
            "the groove name must remain absent",
        ),
        PmxMotionRepairPrecondition(
            f"bones[{branch_index}].parent_index",
            parent_index,
            "the body branch must still be directly attached to the global parent",
        ),
    ) + tuple(
        PmxMotionRepairPrecondition(
            f"bones[{index}].deform_layer",
            model.bones[index].deform_layer,
            "the existing runtime deformation order must remain unchanged",
        )
        for index in descendants
    )
    edits = (
        (
            PmxMotionRepairEdit(
                "add",
                f"{center_path}.name_jp",
                None,
                config.center_name,
                "add the exact VMD root-track name",
            ),
            PmxMotionRepairEdit(
                "add",
                f"{center_path}.position",
                None,
                position,
                "place the control at the selected body anchor",
            ),
            PmxMotionRepairEdit(
                "add",
                f"{center_path}.parent_index",
                None,
                f"bones[{parent_index}]",
                "parent center to the global parent",
            ),
            PmxMotionRepairEdit(
                "add",
                f"{center_path}.bone_flags",
                None,
                flags,
                "expose standard root controls",
            ),
            PmxMotionRepairEdit(
                "add",
                f"{center_path}.deform_layer",
                None,
                parent.deform_layer,
                "evaluate center after its lower-index global parent",
            ),
            PmxMotionRepairEdit(
                "add",
                f"{groove_path}.name_jp",
                None,
                config.groove_name,
                "add a distinct groove control",
            ),
            PmxMotionRepairEdit(
                "add",
                f"{groove_path}.position",
                None,
                position,
                "align the groove with center",
            ),
            PmxMotionRepairEdit(
                "add",
                f"{groove_path}.parent_index",
                None,
                f"added:{config.center_name}",
                "parent groove to the added center",
            ),
            PmxMotionRepairEdit(
                "add",
                f"{groove_path}.bone_flags",
                None,
                flags,
                "expose standard root controls",
            ),
            PmxMotionRepairEdit(
                "add",
                f"{groove_path}.deform_layer",
                None,
                parent.deform_layer,
                "evaluate groove after its lower-index center parent",
            ),
        )
        + tuple(
            PmxMotionRepairEdit(
                "replace",
                f"bones[{index}].deform_layer",
                model.bones[index].deform_layer,
                model.bones[index].deform_layer + layer_offset,
                "preserve runtime order after appended root controls",
            )
            for index in descendants
        )
        + (
            PmxMotionRepairEdit(
                "replace",
                f"bones[{branch_index}].parent_index",
                parent_index,
                f"added:{config.groove_name}",
                "insert root controls above the body branch only",
            ),
        )
    )
    global_parent_name = model.bones[parent_index].name_jp
    evidence = _finding_evidence(report, "active_root_track_unmapped") + (
        PmxMotionRepairEvidence(
            "unique_body_branch",
            f"bones[{branch_index}].parent_index",
            (
                f"global_parent=bones[{parent_index}]/{global_parent_name}",
                f"body_anchor=bones[{anchor_index}]/{anchor.name_jp}",
                f"branch=bones[{branch_index}]/{branch.name_jp}",
            ),
        ),
        PmxMotionRepairEvidence(
            "runtime_validation_pending",
            f"bones[{branch_index}]",
            ("Saba_or_target_player_validation=not_run",),
        ),
        PmxMotionRepairEvidence(
            "runtime_deform_order",
            f"bones[{parent_index}]",
            (
                f"appended_root_layer={parent.deform_layer}",
                f"shifted_descendant_count={len(descendants)}",
                f"descendant_layer_offset={layer_offset}",
            ),
        ),
    )
    return PmxMotionRepairCandidate(
        ROOT_CHAIN_CANDIDATE_ID,
        "root_chain",
        "proposed",
        "medium",
        _source_guards(report),
        preconditions,
        edits,
        evidence,
        conflicts=(_name_map_candidate_id(config.center_name),),
    )


def _name_mapping_candidates(
    report: PmxMotionDiagnosticReport,
    config: PmxMotionRepairConfig,
) -> tuple[PmxMotionRepairCandidate, ...]:
    candidates = []
    active_missing = frozenset(report.name_mapping.active_missing_names)
    ambiguous = frozenset(report.name_mapping.ambiguous_names)
    for name in sorted(active_missing | ambiguous):
        entry = next(
            item for item in report.name_mapping.entries if item.bone_name == name
        )
        status_text = entry.status
        candidates.append(
            PmxMotionRepairCandidate(
                _name_map_candidate_id(name),
                "name_mapping",
                "blocked",
                "none",
                _source_guards(report),
                (
                    PmxMotionRepairPrecondition(
                        f"motion.names[{name!r}].status",
                        status_text,
                        "the exact-name diagnostic result must remain unchanged",
                    ),
                ),
                (
                    PmxMotionRepairEdit(
                        "map",
                        f"motion.bone_name_map[{name!r}]",
                        None,
                        None,
                        "caller must supply one explicit target Bone name",
                    ),
                ),
                _name_mapping_evidence(report, name),
                conflicts=(
                    (ROOT_CHAIN_CANDIDATE_ID,) if name == config.center_name else ()
                ),
                blocked_reason=(
                    "an explicit unique, translatable target that reaches the intended "
                    "body subtree is required; no target is inferred automatically"
                ),
            )
        )
    return tuple(candidates)


def _upper_leg_link_index(chain: PmxIkChainDiagnostic) -> int | None:
    expected_name = f"{chain.controller.name_jp[0]}足"
    matches = [
        index
        for index, link in enumerate(chain.links)
        if link.bone is not None
        and link.bone.name_jp == expected_name
        and link.has_limits
    ]
    return matches[0] if len(matches) == 1 else None


def _leg_ik_candidates(
    report: PmxMotionDiagnosticReport,
) -> tuple[PmxMotionRepairCandidate, ...]:
    candidates = []
    for chain in report.ik_chains:
        link_index = _upper_leg_link_index(chain)
        if link_index is None:
            continue
        link = chain.links[link_index]
        path = f"bones[{chain.controller.index}].ik_links[{link_index}]"
        has_motion_evidence = chain.motion_key_count > 0
        candidates.append(
            PmxMotionRepairCandidate(
                f"leg-ik:remove-upper-leg-limits:{chain.controller.index}",
                "leg_ik",
                "proposed" if has_motion_evidence else "blocked",
                "low" if has_motion_evidence else "none",
                _source_guards(report),
                (
                    PmxMotionRepairPrecondition(
                        f"{path}.bone_index",
                        link.bone_index,
                        "the same upper-leg link must remain at this position",
                    ),
                    PmxMotionRepairPrecondition(
                        f"{path}.limit_min",
                        link.limit_min,
                        "the diagnosed minimum limits must remain unchanged",
                    ),
                    PmxMotionRepairPrecondition(
                        f"{path}.limit_max",
                        link.limit_max,
                        "the diagnosed maximum limits must remain unchanged",
                    ),
                ),
                (
                    PmxMotionRepairEdit(
                        "remove",
                        f"{path}.limit_min",
                        link.limit_min,
                        None,
                        "remove only this upper-leg link minimum",
                    ),
                    PmxMotionRepairEdit(
                        "remove",
                        f"{path}.limit_max",
                        link.limit_max,
                        None,
                        "remove only this upper-leg link maximum",
                    ),
                ),
                (
                    PmxMotionRepairEvidence(
                        "leg_ik_upper_leg_link_limited",
                        path,
                        (
                            f"limit_min={link.limit_min}",
                            f"limit_max={link.limit_max}",
                        ),
                    ),
                    PmxMotionRepairEvidence(
                        "leg_ik_motion_keys",
                        f"motion.bone_tracks[{chain.controller.name_jp!r}]",
                        (f"key_count={chain.motion_key_count}",),
                    ),
                    PmxMotionRepairEvidence(
                        "runtime_validation_pending",
                        path,
                        (
                            "candidate_is_not_a_golden_answer",
                            "Saba_or_target_player_validation=not_run",
                        ),
                    ),
                ),
                blocked_reason=(
                    None
                    if has_motion_evidence
                    else "the VMD has no keys for this IK controller"
                ),
            )
        )
    return tuple(candidates)


def _is_repair_value(value: object) -> bool:
    if value is None or isinstance(value, (str, int, float, bool)):
        return True
    return isinstance(value, tuple) and all(
        item is None or isinstance(item, (str, int, float, bool)) for item in value
    )


def edit_pmx_motion_repair_candidate(
    candidate: PmxMotionRepairCandidate,
    overrides: tuple[PmxMotionRepairEditOverride, ...],
) -> PmxMotionRepairCandidate:
    """创建带有显式 ``after`` 覆盖的不可变候选项副本。

    Args:
        candidate: 由 :func:`propose_pmx_motion_repairs` 返回的候选项。
        overrides: 精确的字段路径与替换用的 ``after`` 值。

    Returns:
        保留受保护元数据与 ``before`` 值的新候选项。

    Raises:
        TypeError: 输入未使用公开的不可变值类型。
        ValueError: 覆盖路径缺失、重复或值无效。

    Note:
        候选项的状态与可信度不可由调用方编辑。被阻止的显式映射只有在
        :func:`select_pmx_motion_repairs` 对照受诊断模型检查目标 Bone 后才会解析。
    """
    if not isinstance(candidate, PmxMotionRepairCandidate):
        raise TypeError("candidate must be PmxMotionRepairCandidate")
    if not isinstance(overrides, tuple) or any(
        not isinstance(item, PmxMotionRepairEditOverride) for item in overrides
    ):
        raise TypeError("overrides must be a tuple of PmxMotionRepairEditOverride")
    override_map: dict[str, RepairValue] = {}
    for item in overrides:
        if not item.field_path:
            raise ValueError("override field_path must not be empty")
        if item.field_path in override_map:
            raise ValueError(f"duplicate override field path: {item.field_path}")
        if not _is_repair_value(item.after):
            raise ValueError(f"invalid repair value for {item.field_path}")
        override_map[item.field_path] = item.after
    known_paths = {item.field_path for item in candidate.edits}
    unknown = sorted(set(override_map) - known_paths)
    if unknown:
        raise ValueError("unknown candidate edit path: " + ", ".join(unknown))
    edits = tuple(
        replace(item, after=override_map.get(item.field_path, item.after))
        for item in candidate.edits
    )
    return replace(candidate, edits=edits)


def _hash_path(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _verify_selection_sources(plan: PmxMotionRepairPlan) -> None:
    for source in (plan.model_source, plan.motion_source):
        if source.origin != "path":
            continue
        if source.path is None or source.sha256 is None:
            raise PmxPlanStaleError(
                f"path-backed {source.file_format} source has no hash guard"
            )
        path = Path(source.path)
        if not path.is_file():
            raise PmxPlanStaleError(
                f"{source.file_format} source no longer exists: {path}"
            )
        if _hash_path(path) != source.sha256:
            raise PmxPlanStaleError(f"{source.file_format} source hash changed: {path}")


def _load_selection_model(
    model_or_path: PmxModel | str | Path,
    plan: PmxMotionRepairPlan,
) -> PmxModel:
    _verify_selection_sources(plan)
    try:
        return _load_model(model_or_path, plan.model_source)
    except (FileNotFoundError, ValueError) as exc:
        raise PmxPlanStaleError(str(exc)) from exc


def _candidate_index(
    plan: PmxMotionRepairPlan,
) -> dict[str, PmxMotionRepairCandidate]:
    result: dict[str, PmxMotionRepairCandidate] = {}
    for candidate in plan.candidates:
        if candidate.candidate_id in result:
            raise PmxPlanError(
                f"plan contains duplicate candidate ID: {candidate.candidate_id}"
            )
        result[candidate.candidate_id] = candidate
    return result


def _validate_plan_source_guards(plan: PmxMotionRepairPlan) -> None:
    expected = tuple(
        _source_guard(source) for source in (plan.model_source, plan.motion_source)
    )
    for candidate in plan.candidates:
        if candidate.source_guards != expected:
            candidate_id = candidate.candidate_id
            raise PmxPlanStaleError(
                f"candidate source guards do not match the plan: {candidate_id}"
            )


def _validate_edited_candidate(
    base: PmxMotionRepairCandidate,
    edited: PmxMotionRepairCandidate,
) -> None:
    if replace(base, edits=edited.edits) != edited:
        raise PmxPlanError(f"candidate protected metadata changed: {base.candidate_id}")
    if len(base.edits) != len(edited.edits):
        raise PmxPlanError(f"candidate edit count changed: {base.candidate_id}")
    for base_edit, edited_edit in zip(base.edits, edited.edits):
        if replace(base_edit, after=edited_edit.after) != edited_edit:
            raise PmxPlanError(f"candidate edit contract changed: {base.candidate_id}")
        if not _is_repair_value(edited_edit.after):
            raise PmxPlanError(
                f"candidate edit has invalid value: {edited_edit.field_path}"
            )


def _model_bone_indices(model: PmxModel, name: str) -> tuple[int, ...]:
    return tuple(
        index for index, bone in enumerate(model.bones) if bone.name_jp == name
    )


def _reaches_body_anchor(
    model: PmxModel,
    start_index: int,
    anchor_names: tuple[str, ...],
) -> bool:
    children: dict[int, list[int]] = defaultdict(list)
    for index, bone in enumerate(model.bones):
        if 0 <= bone.parent_index < len(model.bones):
            children[bone.parent_index].append(index)
    queue: deque[int] = deque([start_index])
    visited = {start_index}
    anchors = frozenset(anchor_names)
    while queue:
        index = queue.popleft()
        if model.bones[index].name_jp in anchors:
            return True
        for child in children.get(index, ()):
            if child not in visited:
                visited.add(child)
                queue.append(child)
    return False


def _edit_map(
    candidate: PmxMotionRepairCandidate,
) -> dict[str, PmxMotionRepairEdit]:
    result: dict[str, PmxMotionRepairEdit] = {}
    for edit in candidate.edits:
        if edit.field_path in result:
            raise PmxPlanError(f"candidate has duplicate edit path: {edit.field_path}")
        result[edit.field_path] = edit
    return result


def _require_finite_vec3(value: RepairValue, field_path: str) -> None:
    if (
        not isinstance(value, tuple)
        or len(value) != 3
        or any(
            isinstance(item, bool)
            or not isinstance(item, (int, float))
            or not math.isfinite(item)
            for item in value
        )
    ):
        raise PmxPlanError(f"{field_path} must be a finite vec3 tuple")


def _plan_id_for(
    diagnostic_fingerprint: str,
    config: PmxMotionRepairConfig,
    candidates: tuple[PmxMotionRepairCandidate, ...],
) -> str:
    material = json.dumps(
        {
            "diagnostic_fingerprint": diagnostic_fingerprint,
            "config": config.to_dict(),
            "candidates": [candidate.to_dict() for candidate in candidates],
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return f"motion-repair:{hashlib.sha256(material).hexdigest()}"


def _selection_id_for(
    plan_id: str,
    diagnostic_fingerprint: str,
    candidates: tuple[PmxMotionRepairCandidate, ...],
) -> str:
    material = json.dumps(
        {
            "plan_id": plan_id,
            "diagnostic_fingerprint": diagnostic_fingerprint,
            "selected_candidates": [item.to_dict() for item in candidates],
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return f"motion-repair-selection:{hashlib.sha256(material).hexdigest()}"


def _validate_root_selection(
    model: PmxModel,
    plan: PmxMotionRepairPlan,
    candidate: PmxMotionRepairCandidate,
) -> PmxMotionRepairCandidate:
    if candidate.status != "proposed":
        raise PmxPlanError(
            f"root-chain candidate is not selectable: {candidate.candidate_id}"
        )
    edits = _edit_map(candidate)
    center_path = f"bones[add:{plan.config.center_name}]"
    groove_path = f"bones[add:{plan.config.groove_name}]"
    required_paths = {
        f"{center_path}.name_jp",
        f"{center_path}.position",
        f"{center_path}.parent_index",
        f"{center_path}.bone_flags",
        f"{center_path}.deform_layer",
        f"{groove_path}.name_jp",
        f"{groove_path}.position",
        f"{groove_path}.parent_index",
        f"{groove_path}.bone_flags",
        f"{groove_path}.deform_layer",
    }
    if not required_paths <= set(edits):
        raise PmxPlanError("root-chain candidate is missing required Bone fields")
    center_name = edits[f"{center_path}.name_jp"].after
    groove_name = edits[f"{groove_path}.name_jp"].after
    if not isinstance(center_name, str) or center_name != plan.config.center_name:
        raise PmxPlanError("root-chain center name must match the active VMD track")
    if not isinstance(groove_name, str) or not groove_name:
        raise PmxPlanError("root-chain groove name must be a non-empty string")
    if center_name == groove_name:
        raise PmxPlanError("root-chain center and groove names must be distinct")
    for name in (center_name, groove_name):
        if _model_bone_indices(model, name):
            raise PmxPlanStaleError(f"root-chain Bone name is no longer absent: {name}")
    _require_finite_vec3(
        edits[f"{center_path}.position"].after,
        f"{center_path}.position",
    )
    _require_finite_vec3(
        edits[f"{groove_path}.position"].after,
        f"{groove_path}.position",
    )
    for path in (f"{center_path}.bone_flags", f"{groove_path}.bone_flags"):
        flags = edits[path].after
        if not isinstance(flags, tuple) or not {
            "rotateable",
            "translateable",
            "visible",
            "enabled",
        } <= set(flags):
            raise PmxPlanError(f"{path} must retain standard root control flags")
    base = next(
        item for item in plan.candidates if item.candidate_id == candidate.candidate_id
    )
    base_edits = _edit_map(base)
    for path in (
        f"{center_path}.deform_layer",
        f"{groove_path}.deform_layer",
    ):
        value = edits[path].after
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or value < 0
            or value != base_edits[path].after
        ):
            raise PmxPlanError(f"{path} must retain the inferred runtime layer")
    layer_edits = tuple(
        item
        for item in candidate.edits
        if _BONE_DEFORM_LAYER_PATH.fullmatch(item.field_path)
    )
    base_layer_edits = tuple(
        item
        for item in base.edits
        if _BONE_DEFORM_LAYER_PATH.fullmatch(item.field_path)
    )
    if layer_edits != base_layer_edits or not layer_edits:
        raise PmxPlanError(
            "root-chain candidate must retain inferred deform-layer shifts"
        )
    for edit in layer_edits:
        match = _BONE_DEFORM_LAYER_PATH.fullmatch(edit.field_path)
        if match is None:  # pragma: no cover - 已在上方过滤
            raise PmxPlanError("root-chain deform-layer path is invalid")
        bone_index = int(match.group(1))
        if not 0 <= bone_index < len(model.bones):
            raise PmxPlanStaleError(
                "root-chain deform-layer Bone index is no longer valid"
            )
        if model.bones[bone_index].deform_layer != edit.before:
            raise PmxPlanStaleError(
                f"root-chain deform layer changed: {edit.field_path}"
            )
    if (
        edits[f"{center_path}.parent_index"].after
        != base_edits[f"{center_path}.parent_index"].after
    ):
        raise PmxPlanError("root-chain global parent reference cannot be changed")
    if edits[f"{groove_path}.parent_index"].after != f"added:{center_name}":
        raise PmxPlanError("root-chain groove must be parented to the added center")
    branch_edits = [
        item
        for item in candidate.edits
        if item.operation == "replace" and _BONE_PARENT_PATH.fullmatch(item.field_path)
    ]
    if len(branch_edits) != 1:
        raise PmxPlanError("root-chain candidate must reparent exactly one body branch")
    branch_edit = branch_edits[0]
    match = _BONE_PARENT_PATH.fullmatch(branch_edit.field_path)
    if match is None:
        raise PmxPlanError("root-chain body branch path is invalid")
    branch_index = int(match.group(1))
    if not 0 <= branch_index < len(model.bones):
        raise PmxPlanStaleError("root-chain body branch index is no longer valid")
    if model.bones[branch_index].parent_index != branch_edit.before:
        raise PmxPlanStaleError("root-chain body branch parent changed")
    if not _reaches_body_anchor(model, branch_index, plan.config.body_anchor_names):
        raise PmxPlanStaleError(
            "root-chain body branch no longer reaches a body anchor"
        )
    if branch_edit.after != f"added:{groove_name}":
        raise PmxPlanError("root-chain body branch must use the added groove")
    return candidate


def _validate_mapping_selection(
    model: PmxModel,
    plan: PmxMotionRepairPlan,
    candidate: PmxMotionRepairCandidate,
) -> PmxMotionRepairCandidate:
    if len(candidate.edits) != 1 or candidate.edits[0].operation != "map":
        raise PmxPlanError("name-mapping candidate must contain one map edit")
    target_name = candidate.edits[0].after
    if not isinstance(target_name, str) or not target_name:
        raise PmxPlanError("name-mapping target must be an explicit Bone name")
    source_name = candidate.candidate_id.removeprefix("name-map:")
    if (
        source_name == plan.config.center_name
        and target_name == plan.config.global_parent_name
    ):
        raise PmxPlanError(
            "mapping center to the global parent would also move its IK descendants"
        )
    indices = _model_bone_indices(model, target_name)
    if len(indices) != 1:
        raise PmxPlanError(
            f"name-mapping target must match exactly one PMX Bone: {target_name!r}"
        )
    target_index = indices[0]
    if not model.bones[target_index].bone_flags.translateable:
        raise PmxPlanError(f"name-mapping target is not translatable: {target_name!r}")
    if not _reaches_body_anchor(model, target_index, plan.config.body_anchor_names):
        raise PmxPlanError(
            f"name-mapping target does not reach a body anchor: {target_name!r}"
        )
    return replace(
        candidate,
        status="proposed",
        confidence="low",
        blocked_reason=None,
    )


def _validate_leg_ik_selection(
    model: PmxModel,
    candidate: PmxMotionRepairCandidate,
) -> PmxMotionRepairCandidate:
    if candidate.status != "proposed":
        raise PmxPlanError(
            f"blocked foot-IK candidate is not selectable: {candidate.candidate_id}"
        )
    matched: list[tuple[int, int, str, PmxMotionRepairEdit]] = []
    for edit in candidate.edits:
        match = _IK_LINK_PATH.fullmatch(edit.field_path)
        if match is None:
            raise PmxPlanError(f"invalid foot-IK edit path: {edit.field_path}")
        matched.append((int(match.group(1)), int(match.group(2)), match.group(3), edit))
    if {item[2] for item in matched} != {"limit_min", "limit_max"}:
        raise PmxPlanError("foot-IK candidate must remove both link limits")
    controllers = {(item[0], item[1]) for item in matched}
    if len(controllers) != 1:
        raise PmxPlanError("foot-IK candidate edits must target one link")
    controller_index, link_index = next(iter(controllers))
    if not 0 <= controller_index < len(model.bones):
        raise PmxPlanStaleError("foot-IK controller index is no longer valid")
    links = model.bones[controller_index].ik_links
    if not 0 <= link_index < len(links):
        raise PmxPlanStaleError("foot-IK link index is no longer valid")
    link = links[link_index]
    current = {
        "limit_min": tuple(link.limit_min) if link.limit_min is not None else None,
        "limit_max": tuple(link.limit_max) if link.limit_max is not None else None,
    }
    for _, _, field_name, edit in matched:
        if current[field_name] != edit.before:
            raise PmxPlanStaleError(f"foot-IK precondition changed: {edit.field_path}")
        if edit.after is not None:
            raise PmxPlanError(
                f"foot-IK limit removal must use None: {edit.field_path}"
            )
    bone_path = f"bones[{controller_index}].ik_links[{link_index}].bone_index"
    bone_preconditions = [
        item for item in candidate.preconditions if item.field_path == bone_path
    ]
    if len(bone_preconditions) != 1:
        raise PmxPlanError("foot-IK candidate has no unique bone-index precondition")
    if link.bone_index != bone_preconditions[0].expected:
        raise PmxPlanStaleError("foot-IK link bone index changed")
    return candidate


def _diagnostic_fingerprint(report: PmxMotionDiagnosticReport) -> str:
    payload = json.dumps(
        report.to_dict(), ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def propose_pmx_motion_repairs(
    model_or_path: PmxModel | str | Path,
    diagnostic: PmxMotionDiagnosticReport,
    config: PmxMotionRepairConfig | None = None,
) -> PmxMotionRepairPlan:
    """根据动作诊断报告提出独立的试运行候选项。

    Args:
        model_or_path: 受诊断的 PMX 模型，或其未更改的只读路径。
        diagnostic: 由 :func:`diagnose_pmx_motion` 返回的报告。
        config: 用于标准根节点链推断的可选精确名称。

    Returns:
        包含独立候选项的不可变、可 JSON 序列化计划。

    Raises:
        FileNotFoundError: 路径输入不存在。
        TypeError: ``diagnostic`` 或 ``config`` 类型错误。
        ValueError: 路径哈希发生变化或配置无效。

    Note:
        本函数绝不修改输入、调用写入器、选定候选项，也绝不把 ``センター``
        映射到 ``全ての親``。在调用方提供并审查目标之前，显式名称映射始终保持阻止状态。
    """
    if not isinstance(diagnostic, PmxMotionDiagnosticReport):
        raise TypeError("diagnostic must be PmxMotionDiagnosticReport")
    if config is None:
        config = PmxMotionRepairConfig()
    elif not isinstance(config, PmxMotionRepairConfig):
        raise TypeError("config must be PmxMotionRepairConfig or None")
    model = _load_model(model_or_path, diagnostic.model_source)
    root_candidate = _root_chain_candidate(model, diagnostic, config)
    candidates = (
        (() if root_candidate is None else (root_candidate,))
        + _name_mapping_candidates(diagnostic, config)
        + _leg_ik_candidates(diagnostic)
    )
    fingerprint = _diagnostic_fingerprint(diagnostic)
    return PmxMotionRepairPlan(
        _plan_id_for(fingerprint, config, candidates),
        diagnostic.schema_version,
        fingerprint,
        diagnostic.model_source,
        diagnostic.motion_source,
        config,
        candidates,
    )


def select_pmx_motion_repairs(
    model_or_path: PmxModel | str | Path,
    plan: PmxMotionRepairPlan,
    request: PmxMotionRepairSelectionRequest,
) -> PmxMotionRepairSelection:
    """校验经调用方编辑的候选项并记录显式选定结果。

    Args:
        model_or_path: 用于构建 ``plan`` 的未更改 PMX 模型或路径。
        plan: 由 :func:`propose_pmx_motion_repairs` 返回的精确试运行计划。
        request: 从该计划中选定的、经调用方编辑的候选项副本。

    Returns:
        不可变且可 JSON 序列化的已验证选定结果。

    Raises:
        TypeError: ``plan`` 或 ``request`` 的公开类型错误。
        PmxPlanStaleError: 源哈希、计划标识或字段值发生了变化。
        PmxPlanError: 候选项无效、被阻止、存在冲突或不完整。

    Note:
        本函数保持只读，不具备应用行为。受保护的候选项元数据不可编辑。
        名称映射只有在其显式目标通过拓扑检查后才会解析。
    """
    if not isinstance(plan, PmxMotionRepairPlan):
        raise TypeError("plan must be PmxMotionRepairPlan")
    if not isinstance(request, PmxMotionRepairSelectionRequest):
        raise TypeError("request must be PmxMotionRepairSelectionRequest")
    if plan.plan_id != _plan_id_for(
        plan.diagnostic_fingerprint,
        plan.config,
        plan.candidates,
    ):
        raise PmxPlanStaleError("plan content no longer matches its plan_id")
    _validate_plan_source_guards(plan)
    if request.plan_id != plan.plan_id:
        raise PmxPlanStaleError("selection request plan_id does not match the plan")
    if request.diagnostic_fingerprint != plan.diagnostic_fingerprint:
        raise PmxPlanStaleError(
            "selection request diagnostic fingerprint does not match the plan"
        )
    if not request.selected_candidates:
        raise PmxPlanError("selection request must contain at least one candidate")
    model = _load_selection_model(model_or_path, plan)
    available = _candidate_index(plan)
    requested: dict[str, PmxMotionRepairCandidate] = {}
    for candidate in request.selected_candidates:
        if not isinstance(candidate, PmxMotionRepairCandidate):
            raise TypeError(
                "selected_candidates must contain PmxMotionRepairCandidate values"
            )
        if candidate.candidate_id in requested:
            raise PmxPlanError(
                f"duplicate selected candidate ID: {candidate.candidate_id}"
            )
        base = available.get(candidate.candidate_id)
        if base is None:
            raise PmxPlanError(
                f"selected candidate is not in this plan: {candidate.candidate_id}"
            )
        _validate_edited_candidate(base, candidate)
        requested[candidate.candidate_id] = candidate
    selected_ids = frozenset(requested)
    for candidate in requested.values():
        missing = sorted(set(candidate.dependencies) - selected_ids)
        if missing:
            raise PmxPlanError(
                f"candidate {candidate.candidate_id} has missing dependencies: "
                + ", ".join(missing)
            )
        conflicts = sorted(set(candidate.conflicts) & selected_ids)
        if conflicts:
            raise PmxPlanError(
                f"candidate {candidate.candidate_id} conflicts with: "
                + ", ".join(conflicts)
            )
        if candidate.status == "unrepairable":
            raise PmxPlanError(
                f"unrepairable candidate cannot be selected: {candidate.candidate_id}"
            )
    ordered = tuple(
        requested[item.candidate_id]
        for item in plan.candidates
        if item.candidate_id in requested
    )
    resolved = []
    for candidate in ordered:
        if candidate.category == "root_chain":
            resolved.append(_validate_root_selection(model, plan, candidate))
        elif candidate.category == "name_mapping":
            resolved.append(_validate_mapping_selection(model, plan, candidate))
        elif candidate.category == "leg_ik":
            resolved.append(_validate_leg_ik_selection(model, candidate))
        else:
            raise PmxPlanError(f"unsupported repair category: {candidate.category!r}")
    source_guards = tuple(
        _source_guard(source) for source in (plan.model_source, plan.motion_source)
    )
    return PmxMotionRepairSelection(
        _selection_id_for(
            plan.plan_id,
            plan.diagnostic_fingerprint,
            tuple(resolved),
        ),
        plan.plan_id,
        plan.diagnostic_fingerprint,
        source_guards,
        tuple(resolved),
    )


def _path_source(
    plan: PmxMotionRepairPlan,
    file_format: Literal["pmx", "vmd"],
) -> tuple[Path, str]:
    source = plan.model_source if file_format == "pmx" else plan.motion_source
    if source.origin != "path" or source.path is None or source.sha256 is None:
        raise PmxPlanError(
            f"motion repair apply requires a hash-guarded path {file_format} source"
        )
    return Path(source.path).expanduser().resolve(), source.sha256


def _validate_apply_output_path(
    plan: PmxMotionRepairPlan,
    request: PmxMotionRepairApplyRequest,
) -> Path:
    target = Path(request.output_path).expanduser().resolve()
    if target.suffix.lower() != ".pmx":
        raise PmxPlanError("motion repair output_path must use the .pmx suffix")
    model_path, _ = _path_source(plan, "pmx")
    motion_path, _ = _path_source(plan, "vmd")
    if target in {model_path, motion_path}:
        raise PmxPlanError("motion repair output cannot overwrite a source asset")
    if os.path.lexists(target):
        raise PmxPlanError("motion repair output_path must not already exist")
    if not target.parent.is_dir():
        raise PmxPlanError("motion repair output parent directory does not exist")
    return target


def _selection_request_candidates(
    plan: PmxMotionRepairPlan,
    selection: PmxMotionRepairSelection,
) -> tuple[PmxMotionRepairCandidate, ...]:
    available = _candidate_index(plan)
    request_candidates = []
    for selected in selection.selected_candidates:
        base = available.get(selected.candidate_id)
        if base is None:
            raise PmxPlanStaleError(
                f"selection candidate is no longer in the plan: {selected.candidate_id}"
            )
        request_candidates.append(replace(base, edits=selected.edits))
    return tuple(request_candidates)


def _revalidate_apply_selection(
    model_path: Path,
    plan: PmxMotionRepairPlan,
    selection: PmxMotionRepairSelection,
) -> None:
    if selection.selection_id != _selection_id_for(
        selection.plan_id,
        selection.diagnostic_fingerprint,
        selection.selected_candidates,
    ):
        raise PmxPlanStaleError("selection content no longer matches its selection_id")
    refreshed = select_pmx_motion_repairs(
        model_path,
        plan,
        PmxMotionRepairSelectionRequest(
            selection.plan_id,
            selection.diagnostic_fingerprint,
            _selection_request_candidates(plan, selection),
        ),
    )
    if refreshed != selection:
        raise PmxPlanStaleError("selection no longer matches the validated plan")


def _apply_vec3(value: RepairValue, field_path: str) -> tuple[float, float, float]:
    _require_finite_vec3(value, field_path)
    if not isinstance(value, tuple):
        raise PmxPlanError(f"{field_path} must be a finite vec3 tuple")
    converted: list[float] = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise PmxPlanError(f"{field_path} must be a finite vec3 tuple")
        converted.append(float(item))
    return converted[0], converted[1], converted[2]


def _apply_bone_flags(value: RepairValue, field_path: str) -> BoneFlags:
    if not isinstance(value, tuple):
        raise PmxPlanError(f"{field_path} must be a tuple of Bone flag names")
    names_list: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise PmxPlanError(f"{field_path} must be a tuple of Bone flag names")
        names_list.append(item)
    names = frozenset(names_list)
    known = {
        "tail_usebonelink",
        "rotateable",
        "translateable",
        "visible",
        "enabled",
        "ik",
        "inherit_local",
        "inherit_rot",
        "inherit_trans",
        "has_fixedaxis",
        "has_localaxis",
        "deform_after_phys",
        "has_external_parent",
    }
    unknown = sorted(names - known)
    if unknown:
        raise PmxPlanError(
            f"{field_path} contains unknown Bone flags: {', '.join(unknown)}"
        )
    return BoneFlags(
        tail_usebonelink="tail_usebonelink" in names,
        rotateable="rotateable" in names,
        translateable="translateable" in names,
        visible="visible" in names,
        enabled="enabled" in names,
        ik="ik" in names,
        inherit_local="inherit_local" in names,
        inherit_rot="inherit_rot" in names,
        inherit_trans="inherit_trans" in names,
        has_fixedaxis="has_fixedaxis" in names,
        has_localaxis="has_localaxis" in names,
        deform_after_phys="deform_after_phys" in names,
        has_external_parent="has_external_parent" in names,
    )


def _apply_root_candidate(
    model: PmxModel,
    plan: PmxMotionRepairPlan,
    candidate: PmxMotionRepairCandidate,
) -> tuple[PmxMotionRepairAppliedEdit, ...]:
    edits = _edit_map(candidate)
    center_prefix = f"bones[add:{plan.config.center_name}]"
    center_name = edits[f"{center_prefix}.name_jp"].after
    if not isinstance(center_name, str):
        raise PmxPlanError("root-chain center name must be a string")
    groove_prefix = f"bones[add:{plan.config.groove_name}]"
    groove_name = edits[f"{groove_prefix}.name_jp"].after
    if not isinstance(groove_name, str):
        raise PmxPlanError("root-chain groove name must be a string")
    center_parent = edits[f"{center_prefix}.parent_index"].after
    parent_match = (
        _BONE_REFERENCE.fullmatch(center_parent)
        if isinstance(center_parent, str)
        else None
    )
    if parent_match is None:
        raise PmxPlanError("root-chain center parent reference is invalid")
    parent_index = int(parent_match.group(1))
    center_position = _apply_vec3(
        edits[f"{center_prefix}.position"].after,
        f"{center_prefix}.position",
    )
    groove_position = _apply_vec3(
        edits[f"{groove_prefix}.position"].after,
        f"{groove_prefix}.position",
    )
    center_flags_value = edits[f"{center_prefix}.bone_flags"].after
    groove_flags_value = edits[f"{groove_prefix}.bone_flags"].after
    center_layer = edits[f"{center_prefix}.deform_layer"].after
    groove_layer = edits[f"{groove_prefix}.deform_layer"].after
    for field_path, value in (
        (f"{center_prefix}.deform_layer", center_layer),
        (f"{groove_prefix}.deform_layer", groove_layer),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise PmxPlanError(f"{field_path} must be a non-negative integer")
    center_index = len(model.bones)
    model.bones.append(
        PmxBone(
            name_jp=center_name,
            position=list(center_position),
            parent_index=parent_index,
            deform_layer=center_layer,
            bone_flags=_apply_bone_flags(
                center_flags_value,
                f"{center_prefix}.bone_flags",
            ),
        )
    )
    groove_index = len(model.bones)
    model.bones.append(
        PmxBone(
            name_jp=groove_name,
            position=list(groove_position),
            parent_index=center_index,
            deform_layer=groove_layer,
            bone_flags=_apply_bone_flags(
                groove_flags_value,
                f"{groove_prefix}.bone_flags",
            ),
        )
    )
    for edit in candidate.edits:
        layer_match = _BONE_DEFORM_LAYER_PATH.fullmatch(edit.field_path)
        if layer_match is None:
            continue
        layer = edit.after
        if isinstance(layer, bool) or not isinstance(layer, int) or layer < 0:
            raise PmxPlanError(f"{edit.field_path} must be a non-negative integer")
        model.bones[int(layer_match.group(1))].deform_layer = layer
    branch_edits = [
        item
        for item in candidate.edits
        if item.operation == "replace" and _BONE_PARENT_PATH.fullmatch(item.field_path)
    ]
    if len(branch_edits) != 1:
        raise PmxPlanError("root-chain candidate must reparent one body branch")
    branch_edit = branch_edits[0]
    branch_match = _BONE_PARENT_PATH.fullmatch(branch_edit.field_path)
    if branch_match is None:
        raise PmxPlanError("root-chain body branch path is invalid")
    model.bones[int(branch_match.group(1))].parent_index = groove_index

    concrete: list[PmxMotionRepairAppliedEdit] = []
    prefixes = {center_prefix: center_index, groove_prefix: groove_index}
    for edit in candidate.edits:
        output_path = edit.field_path
        after = edit.after
        for prefix, bone_index in prefixes.items():
            if output_path.startswith(prefix):
                output_path = f"bones[{bone_index}]" + output_path[len(prefix) :]
                break
        if edit.field_path.endswith(".parent_index"):
            if edit.field_path.startswith(center_prefix):
                after = parent_index
            elif edit.field_path.startswith(groove_prefix):
                after = center_index
            else:
                after = groove_index
        concrete.append(
            PmxMotionRepairAppliedEdit(
                candidate.candidate_id,
                edit.operation,
                edit.field_path,
                output_path,
                edit.before,
                after,
            )
        )
    return tuple(concrete)


def _apply_leg_ik_candidate(
    model: PmxModel,
    candidate: PmxMotionRepairCandidate,
) -> tuple[PmxMotionRepairAppliedEdit, ...]:
    matches = []
    for edit in candidate.edits:
        match = _IK_LINK_PATH.fullmatch(edit.field_path)
        if match is None:
            raise PmxPlanError(f"invalid foot-IK edit path: {edit.field_path}")
        matches.append((int(match.group(1)), int(match.group(2)), edit))
    controller_index, link_index, _ = matches[0]
    links = deepcopy(model.bones[controller_index].ik_links)
    link = links[link_index]
    link.limit_min = None
    link.limit_max = None
    link.has_limits = False
    model.bones[controller_index].ik_links = links
    return tuple(
        PmxMotionRepairAppliedEdit(
            candidate.candidate_id,
            edit.operation,
            edit.field_path,
            edit.field_path,
            edit.before,
            edit.after,
        )
        for _, _, edit in matches
    )


def _selected_name_mapping(
    candidate: PmxMotionRepairCandidate,
) -> PmxMotionRepairNameMapping:
    if len(candidate.edits) != 1 or not isinstance(candidate.edits[0].after, str):
        raise PmxPlanError("selected name mapping has no explicit target")
    return PmxMotionRepairNameMapping(
        candidate.candidate_id,
        candidate.candidate_id.removeprefix("name-map:"),
        candidate.edits[0].after,
    )


def _publish_new_pmx(target: Path, data: bytes) -> None:
    stream = tempfile.NamedTemporaryFile(
        mode="wb",
        prefix=f".{target.name}.",
        suffix=".tmp",
        dir=target.parent,
        delete=False,
    )
    temporary_path = Path(stream.name)
    try:
        with stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary_path, target)
    except FileExistsError as exc:
        raise PmxPlanError(
            "motion repair output_path was created concurrently"
        ) from exc
    except OSError as exc:
        raise PmxPlanError(f"motion repair output publish failed: {exc}") from exc
    finally:
        temporary_path.unlink(missing_ok=True)


def _preservable_group_morph_issues(model: PmxModel) -> tuple[str, ...]:
    """仅当不存在其他问题时，返回源 Group Morph 的违规项。"""
    try:
        validate_pmx_model(model)
    except PmxValidationError as exc:
        if not (
            exc.field.startswith("morphs[") and exc.expected == "non-group morph target"
        ):
            raise PmxTransactionError(str(exc), field_path=exc.field) from exc
    else:
        return ()

    probe = deepcopy(model)
    non_group_indices = tuple(
        index
        for index, morph in enumerate(probe.morphs)
        if morph.morph_type is not MorphType.GROUP
    )
    issues: list[str] = []
    for morph_index, morph in enumerate(probe.morphs):
        if morph.morph_type is not MorphType.GROUP:
            continue
        for item_index, item in enumerate(morph.items):
            if not isinstance(item, PmxMorphItemGroup):
                continue
            target = item.morph_index
            if not 0 <= target < len(probe.morphs):
                continue
            if probe.morphs[target].morph_type is not MorphType.GROUP:
                continue
            field = f"morphs[{morph_index}].items[{item_index}].morph_index"
            issues.append(
                str(PmxValidationError(field, "non-group morph target", target))
            )
            replacement = next(
                (index for index in non_group_indices if index != morph_index),
                None,
            )
            if replacement is None:
                raise PmxTransactionError(
                    "source Group Morph validation probe has no non-group target",
                    field_path=field,
                )
            item.morph_index = replacement

    if not issues:
        raise PmxTransactionError(
            "source validation failed without a preservable Group Morph issue"
        )
    try:
        validate_pmx_model(probe)
    except PmxValidationError as exc:
        raise PmxTransactionError(str(exc), field_path=exc.field) from exc
    return tuple(issues)


def _bone_index_capacity(index_size: int) -> int:
    return {1: 128, 2: 32_768, 4: 2**31}[index_size]


def _encode_source_preserved_bones(
    document: PmxDocument,
    model: PmxModel,
) -> bytes:
    """仅重建 Bone 区段，并保留其余所有源字节。"""
    baseline = document.model
    if len(model.bones) < len(baseline.bones):
        raise PmxTransactionError(
            "source-preserved Bone repair cannot delete existing Bone records",
            field_path="bones",
        )
    capacity = _bone_index_capacity(baseline.header.bone_index_size)
    if len(model.bones) > capacity:
        raise PmxTransactionError(
            "source-preserved Bone repair would require a wider Bone index",
            field_path="header.bone_index_size",
        )

    comparison = deepcopy(model)
    comparison.bones = deepcopy(baseline.bones)
    mismatch = find_semantic_mismatch(comparison, baseline)
    if mismatch is not None:
        raise PmxTransactionError(
            f"source-preserved Bone repair changed a non-Bone field: {mismatch}"
        )
    try:
        validate_pmx_bone_section(model, limits=document.limits)
    except PmxValidationError as exc:
        raise PmxTransactionError(str(exc), field_path=exc.field) from exc

    section = next(
        (item for item in document.report.sections if item.name == "bones"),
        None,
    )
    if section is None:
        raise PmxTransactionError("source document has no complete Bone section")
    spans = tuple(
        document.record_span_for(f"bones[{index}]")
        for index in range(len(baseline.bones))
    )
    expected_start = section.start_offset + 4
    if spans:
        contiguous = spans[0].start_offset == expected_start
        contiguous = contiguous and spans[-1].end_offset == section.end_offset
        contiguous = contiguous and all(
            left.end_offset == right.start_offset
            for left, right in zip(spans, spans[1:])
        )
    else:
        contiguous = expected_start == section.end_offset
    if not contiguous:
        raise PmxTransactionError(
            "source document does not expose a contiguous complete Bone section"
        )
    encoded_count = struct.unpack_from(
        "<i", document.source_bytes, section.start_offset
    )[0]
    if encoded_count != len(baseline.bones):
        raise PmxTransactionError("source Bone count does not match tracked records")

    try:
        bone_bytes = b"".join(
            _encode_bone_record(bone, baseline.header) for bone in model.bones
        )
    except (KeyError, UnicodeEncodeError, struct.error, OverflowError) as exc:
        raise PmxTransactionError(
            f"could not encode repaired Bone section: {exc}"
        ) from exc
    replacement = struct.pack("<i", len(model.bones)) + bone_bytes
    output: bytes = (
        document.source_bytes[: section.start_offset]
        + replacement
        + document.source_bytes[section.end_offset :]
    )
    if len(output) > document.limits.max_source_bytes:
        raise PmxTransactionError("repaired PMX exceeds max_source_bytes")
    try:
        reparsed = document.strict_reparse(output)
    except PmxPatchError as exc:
        raise PmxTransactionError(str(exc)) from exc
    mismatch = find_semantic_mismatch(reparsed, model)
    if mismatch is not None:
        raise PmxTransactionError(
            f"source-preserved Bone repair changed semantics: {mismatch}"
        )
    output_section = next(
        item for item in reparsed.parse_report.sections if item.name == "bones"
    )
    if (
        output[: section.start_offset] != document.source_bytes[: section.start_offset]
        or output[output_section.end_offset :]
        != document.source_bytes[section.end_offset :]
    ):
        raise PmxTransactionError(
            "source-preserved Bone repair changed bytes outside the Bone section"
        )
    return output


def apply_pmx_motion_repairs(
    model_path: str | Path,
    plan: PmxMotionRepairPlan,
    selection: PmxMotionRepairSelection,
    request: PmxMotionRepairApplyRequest,
) -> PmxMotionRepairApplyResult:
    """将一份已验证的选定结果应用到新的、经过验证的 PMX 输出。

    Args:
        model_path: 诊断时使用的未更改的、基于路径的 PMX 源。
        plan: 选定时使用的精确试运行修复计划。
        selection: 由 :func:`select_pmx_motion_repairs` 返回的精确结果。
        request: 选定标识以及一个新的、尚不存在的 PMX 输出路径。

    Returns:
        不可变且可 JSON 序列化的输出哈希、具体 PMX 差异、保留的源问题，
        以及显式的运行时名称映射。

    Raises:
        TypeError: 公开值或 ``model_path`` 的类型错误。
        PmxPlanStaleError: 计划、选定结果、源哈希或前置条件发生了变化。
        PmxPlanError: 输出路径或选定操作无法安全应用。
        PmxTransactionError: PMX 校验或严格重解析失败。

    Note:
        本函数要求 PMX/VMD 源为带哈希守卫的路径，绝不覆盖已有路径，也绝不写入 VMD。
        名称映射返回给操作层调用方，不会嵌入 PMX 输出。
    """
    if not isinstance(model_path, (str, Path)):
        raise TypeError("model_path must be a path-backed PMX source")
    if not isinstance(plan, PmxMotionRepairPlan):
        raise TypeError("plan must be PmxMotionRepairPlan")
    if not isinstance(selection, PmxMotionRepairSelection):
        raise TypeError("selection must be PmxMotionRepairSelection")
    if not isinstance(request, PmxMotionRepairApplyRequest):
        raise TypeError("request must be PmxMotionRepairApplyRequest")
    if request.schema_version != APPLY_REQUEST_SCHEMA_VERSION:
        raise PmxPlanStaleError("apply request schema_version is not supported")
    if plan.schema_version != SCHEMA_VERSION or plan.dry_run is not True:
        raise PmxPlanStaleError("repair plan schema or dry_run marker changed")
    if selection.schema_version != SELECTION_SCHEMA_VERSION:
        raise PmxPlanStaleError("repair selection schema_version changed")
    if request.selection_id != selection.selection_id:
        raise PmxPlanStaleError("apply request selection_id does not match selection")
    if request.plan_id != plan.plan_id or selection.plan_id != plan.plan_id:
        raise PmxPlanStaleError("apply plan_id does not match plan and selection")
    if (
        request.diagnostic_fingerprint != plan.diagnostic_fingerprint
        or selection.diagnostic_fingerprint != plan.diagnostic_fingerprint
    ):
        raise PmxPlanStaleError(
            "apply diagnostic fingerprint does not match plan and selection"
        )

    expected_model_path, source_pmx_sha256 = _path_source(plan, "pmx")
    _, source_vmd_sha256 = _path_source(plan, "vmd")
    actual_model_path = Path(model_path).expanduser().resolve()
    if actual_model_path != expected_model_path:
        raise PmxPlanStaleError("apply model path does not match the repair plan")
    target = _validate_apply_output_path(plan, request)
    _revalidate_apply_selection(actual_model_path, plan, selection)

    from pypmxvmd.common.pmx.transaction import PmxEditTransaction

    document = PmxDocument.from_file(actual_model_path)
    if hashlib.sha256(document.source_bytes).hexdigest() != source_pmx_sha256:
        raise PmxPlanStaleError("PMX source changed before apply transaction")
    preserved_issues = _preservable_group_morph_issues(document.model)

    applied_edits: list[PmxMotionRepairAppliedEdit] = []
    name_mappings: list[PmxMotionRepairNameMapping] = []
    transaction = PmxEditTransaction(document)
    try:
        for candidate in selection.selected_candidates:
            if candidate.category == "root_chain":
                applied_edits.extend(
                    _apply_root_candidate(transaction.model, plan, candidate)
                )
            elif candidate.category == "leg_ik":
                applied_edits.extend(
                    _apply_leg_ik_candidate(transaction.model, candidate)
                )
            elif candidate.category == "name_mapping":
                name_mappings.append(_selected_name_mapping(candidate))
            else:
                raise PmxPlanError(
                    f"unsupported repair category during apply: {candidate.category!r}"
                )
        if preserved_issues:
            output_bytes = _encode_source_preserved_bones(
                document,
                transaction.model,
            )
            write_mode: RepairWriteMode = "source-preserved-bone-section"
        else:
            output_bytes = transaction.commit().output_bytes
            write_mode = "canonical"
    except BaseException:
        transaction.rollback()
        raise

    _verify_selection_sources(plan)
    _publish_new_pmx(target, output_bytes)
    try:
        _verify_selection_sources(plan)
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return PmxMotionRepairApplyResult(
        selection.selection_id,
        plan.plan_id,
        plan.diagnostic_fingerprint,
        selection.candidate_ids,
        source_pmx_sha256,
        source_vmd_sha256,
        str(target),
        hashlib.sha256(output_bytes).hexdigest(),
        len(output_bytes),
        tuple(applied_edits),
        tuple(name_mappings),
        preserved_issues,
        write_mode,
    )


__all__ = [
    "PmxMotionRepairAppliedEdit",
    "PmxMotionRepairApplyRequest",
    "PmxMotionRepairApplyResult",
    "PmxMotionRepairCandidate",
    "PmxMotionRepairConfig",
    "PmxMotionRepairEdit",
    "PmxMotionRepairEditOverride",
    "PmxMotionRepairEvidence",
    "PmxMotionRepairPlan",
    "PmxMotionRepairPrecondition",
    "PmxMotionRepairSelection",
    "PmxMotionRepairSelectionRequest",
    "PmxMotionRepairSourceGuard",
    "PmxMotionRepairNameMapping",
    "apply_pmx_motion_repairs",
    "edit_pmx_motion_repair_candidate",
    "propose_pmx_motion_repairs",
    "select_pmx_motion_repairs",
]
