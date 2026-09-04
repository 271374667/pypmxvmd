"""Read-only repair candidates derived from PMX/VMD motion diagnostics.

The module turns deterministic diagnostic evidence into auditable dry-run
candidates. It does not mutate a model, call a writer, or apply a candidate.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, fields, is_dataclass
from pathlib import Path
from typing import Literal, Mapping, TypeAlias

from pypmxvmd.common.models.pmx import PmxModel
from pypmxvmd.common.parsers.pmx_parser import PmxParser
from pypmxvmd.common.pmx.motion_diagnostics import (
    PmxIkChainDiagnostic,
    PmxMotionDiagnosticReport,
    PmxMotionSource,
)

JsonScalar: TypeAlias = str | int | float | bool | None
JsonValue: TypeAlias = JsonScalar | list["JsonValue"] | dict[str, "JsonValue"]
RepairValue: TypeAlias = JsonScalar | tuple[JsonScalar, ...]
RepairCategory: TypeAlias = Literal["root_chain", "name_mapping", "leg_ik"]
RepairStatus: TypeAlias = Literal["proposed", "blocked", "unrepairable"]
RepairOperation: TypeAlias = Literal["add", "replace", "remove", "map"]
RepairConfidence: TypeAlias = Literal["none", "low", "medium", "high"]

SCHEMA_VERSION = "pypmxvmd-motion-repair-plan/v1"
ROOT_CHAIN_CANDIDATE_ID = "root-chain:standard-center-groove"


def _json_value(value: object) -> JsonValue:
    """Convert supported immutable repair values to deterministic JSON data."""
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
    """Provide deterministic JSON conversion for immutable repair values."""

    def to_dict(self) -> dict[str, JsonValue]:
        """Return a JSON-compatible representation of this value."""
        result = _json_value(self)
        if not isinstance(result, dict):
            raise TypeError("repair value must serialize to an object")
        return result


@dataclass(frozen=True, slots=True)
class PmxMotionRepairConfig(_RepairValue):
    """Configure the standard root-chain shape used by candidate inference.

    Attributes:
        center_name: Exact PMX/VMD name for the center control.
        groove_name: Exact PMX name for the groove control.
        global_parent_name: Exact PMX name for the global parent control.
        body_anchor_names: Ordered names used to locate a body-root descendant.

    Note:
        These names define candidate evidence only. They never create aliases.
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
    """Protect one diagnostic source by its recorded identity and hash."""

    file_format: Literal["pmx", "vmd"]
    origin: Literal["path", "memory"]
    path: str | None
    sha256: str | None


@dataclass(frozen=True, slots=True)
class PmxMotionRepairPrecondition(_RepairValue):
    """Describe one field value that must still hold before a future apply."""

    field_path: str
    expected: RepairValue
    rationale: str


@dataclass(frozen=True, slots=True)
class PmxMotionRepairEdit(_RepairValue):
    """Describe one caller-editable dry-run field operation."""

    operation: RepairOperation
    field_path: str
    before: RepairValue
    after: RepairValue
    rationale: str


@dataclass(frozen=True, slots=True)
class PmxMotionRepairEvidence(_RepairValue):
    """Link one candidate to diagnostic facts and their field context."""

    code: str
    field_path: str | None
    facts: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PmxMotionRepairCandidate(_RepairValue):
    """Represent one independent, immutable dry-run repair candidate.

    Attributes:
        candidate_id: Stable semantic identifier, independent of list ordering.
        category: Root-chain, explicit name-mapping, or foot-IK candidate family.
        status: Whether the candidate is proposed, blocked, or not repairable here.
        confidence: Qualitative evidence level without implying calibration.
        source_guards: PMX/VMD identities and hashes recorded by diagnosis.
        preconditions: Existing field facts required by a future apply stage.
        edits: Proposed caller-editable field operations; never applied here.
        evidence: Diagnostic facts supporting or blocking the proposal.
        dependencies: Candidate IDs that would have to be selected with this one.
        conflicts: Candidate IDs that must not be applied together with this one.
        blocked_reason: Decision or evidence still required from the caller.
        unrepairable_reason: Reason this protocol cannot safely form a repair.

    Note:
        Use :func:`dataclasses.replace` to create an edited immutable copy. The
        current module intentionally has no selection or apply operation.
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
    """Collect deterministic, read-only candidates for one diagnostic report."""

    plan_id: str
    diagnostic_schema_version: str
    diagnostic_fingerprint: str
    model_source: PmxMotionSource
    motion_source: PmxMotionSource
    candidates: tuple[PmxMotionRepairCandidate, ...]
    dry_run: bool = True
    schema_version: str = SCHEMA_VERSION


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
    )
    edits = (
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
            "replace",
            f"bones[{branch_index}].parent_index",
            parent_index,
            f"added:{config.groove_name}",
            "insert root controls above the body branch only",
        ),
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
    """Propose independent dry-run candidates from a motion diagnostic report.

    Args:
        model_or_path: The diagnosed PMX model or its unchanged read-only path.
        diagnostic: A report returned by :func:`diagnose_pmx_motion`.
        config: Optional exact names used for standard root-chain inference.

    Returns:
        An immutable, JSON-serializable plan containing independent candidates.

    Raises:
        FileNotFoundError: A path input does not exist.
        TypeError: ``diagnostic`` or ``config`` has the wrong type.
        ValueError: A path hash changed or configuration is invalid.

    Note:
        The function never mutates the input, calls a writer, selects a candidate,
        or maps ``センター`` to ``全ての親``. Explicit name mapping remains blocked
        until the caller supplies and reviews a target.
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
    plan_material = json.dumps(
        {
            "diagnostic_fingerprint": fingerprint,
            "config": config.to_dict(),
            "candidates": [candidate.to_dict() for candidate in candidates],
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return PmxMotionRepairPlan(
        f"motion-repair:{hashlib.sha256(plan_material).hexdigest()}",
        diagnostic.schema_version,
        fingerprint,
        diagnostic.model_source,
        diagnostic.motion_source,
        candidates,
    )


__all__ = [
    "PmxMotionRepairCandidate",
    "PmxMotionRepairConfig",
    "PmxMotionRepairEdit",
    "PmxMotionRepairEvidence",
    "PmxMotionRepairPlan",
    "PmxMotionRepairPrecondition",
    "PmxMotionRepairSourceGuard",
    "propose_pmx_motion_repairs",
]
