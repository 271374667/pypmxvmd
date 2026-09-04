"""Contracts for read-only PMX/VMD motion repair candidates."""

import hashlib
import json
import struct
from copy import deepcopy
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from typing import cast

import pytest

import pypmxvmd
import pypmxvmd.common.pmx.motion_repair as motion_repair_module
from pypmxvmd.common.models.pmx import (
    BoneFlags,
    PmxBone,
    PmxBoneIkLink,
    PmxHeader,
    PmxModel,
    PmxMorph,
    PmxMorphItemBone,
    PmxMorphItemGroup,
)
from pypmxvmd.common.models.vmd import VmdBoneFrame, VmdHeader, VmdMotion
from pypmxvmd.common.pmx import MorphType, propose_pmx_motion_repairs


def _control_flags(*, ik: bool = False) -> BoneFlags:
    return BoneFlags(
        rotateable=True,
        translateable=True,
        visible=True,
        enabled=True,
        ik=ik,
    )


def _repair_model(
    *,
    include_center: bool = False,
    limited: bool = True,
    include_anchor: bool = True,
    include_mapping_target: bool = False,
) -> PmxModel:
    model = PmxModel()
    model.header = PmxHeader(version=2.0, name_jp="候補テスト")
    model.bones = [
        PmxBone(
            name_jp="全ての親",
            position=[0.0, 8.0, 0.0],
            parent_index=-1,
            bone_flags=_control_flags(),
        )
    ]
    parent_index = 0
    if include_center:
        model.bones.extend(
            [
                PmxBone(
                    name_jp="センター",
                    position=[0.0, 8.0, 0.0],
                    parent_index=0,
                    bone_flags=_control_flags(),
                ),
                PmxBone(
                    name_jp="グルーブ",
                    position=[0.0, 8.0, 0.0],
                    parent_index=1,
                    bone_flags=_control_flags(),
                ),
            ]
        )
        parent_index = 2
    if include_mapping_target:
        mapping_index = len(model.bones)
        model.bones.append(
            PmxBone(
                name_jp="移動親",
                position=[0.0, 8.0, 0.0],
                parent_index=parent_index,
                bone_flags=_control_flags(),
            )
        )
        parent_index = mapping_index
    anchor_name = "腰" if include_anchor else "胴体"
    waist_index = len(model.bones)
    model.bones.append(
        PmxBone(
            name_jp=anchor_name,
            position=[0.0, 9.0, 0.0],
            parent_index=parent_index,
        )
    )
    for side in ("左", "右"):
        upper_index = len(model.bones)
        model.bones.extend(
            [
                PmxBone(name_jp=f"{side}足", parent_index=waist_index),
                PmxBone(name_jp=f"{side}ひざ", parent_index=upper_index),
                PmxBone(name_jp=f"{side}足首", parent_index=upper_index + 1),
            ]
        )
        upper_link = (
            PmxBoneIkLink(
                upper_index,
                limit_min=[-0.5, -0.25, -0.125],
                limit_max=[0.5, 0.25, 0.125],
            )
            if limited
            else PmxBoneIkLink(upper_index)
        )
        model.bones.append(
            PmxBone(
                name_jp=f"{side}足ＩＫ",
                parent_index=0,
                bone_flags=_control_flags(ik=True),
                ik_target_index=upper_index + 2,
                ik_loop_count=40,
                ik_angle_limit=2.0,
                ik_links=[
                    PmxBoneIkLink(
                        upper_index + 1,
                        limit_min=[-3.1415926, 0.0, 0.0],
                        limit_max=[-0.0087266, 0.0, 0.0],
                    ),
                    upper_link,
                ],
            )
        )
    assert model.validate()
    return model


def _repair_motion(*, include_ik_keys: bool = True) -> VmdMotion:
    motion = VmdMotion()
    motion.header = VmdHeader(version=2, model_name="候補モーション")
    motion.bone_frames = [
        VmdBoneFrame(bone_name="センター", frame_number=0),
        VmdBoneFrame(
            bone_name="センター",
            frame_number=10,
            position=[1.0, 2.0, 3.0],
        ),
    ]
    if include_ik_keys:
        motion.bone_frames.extend(
            [
                VmdBoneFrame(bone_name="左足ＩＫ", frame_number=10),
                VmdBoneFrame(bone_name="右足ＩＫ", frame_number=10),
            ]
        )
    return motion


def _candidate(
    plan: pypmxvmd.PmxMotionRepairPlan,
    candidate_id: str,
) -> pypmxvmd.PmxMotionRepairCandidate:
    return next(item for item in plan.candidates if item.candidate_id == candidate_id)


def _selection_request(
    plan: pypmxvmd.PmxMotionRepairPlan,
    *candidates: pypmxvmd.PmxMotionRepairCandidate,
) -> pypmxvmd.PmxMotionRepairSelectionRequest:
    return pypmxvmd.PmxMotionRepairSelectionRequest(
        plan.plan_id,
        plan.diagnostic_fingerprint,
        candidates,
    )


def _replace_plan_candidates(
    plan: pypmxvmd.PmxMotionRepairPlan,
    candidates: tuple[pypmxvmd.PmxMotionRepairCandidate, ...],
) -> pypmxvmd.PmxMotionRepairPlan:
    material = json.dumps(
        {
            "diagnostic_fingerprint": plan.diagnostic_fingerprint,
            "config": plan.config.to_dict(),
            "candidates": [candidate.to_dict() for candidate in candidates],
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return replace(
        plan,
        plan_id=f"motion-repair:{hashlib.sha256(material).hexdigest()}",
        candidates=candidates,
    )


def _assert_parent_runtime_order(model: PmxModel, bone_index: int) -> None:
    """Assert that a Bone's parent is evaluated before the child."""
    bone = model.bones[bone_index]
    if bone.parent_index < 0:
        return
    parent = model.bones[bone.parent_index]
    assert parent.deform_layer < bone.deform_layer or (
        parent.deform_layer == bone.deform_layer and bone.parent_index < bone_index
    )


def test_proposes_independent_root_mapping_and_leg_ik_candidates() -> None:
    model = _repair_model()
    motion = _repair_motion()
    model_before = deepcopy(model)
    motion_before = deepcopy(motion)
    diagnostic = pypmxvmd.diagnose_pmx_motion(model, motion)

    plan = pypmxvmd.propose_pmx_motion_repairs(model, diagnostic)

    assert plan.dry_run is True
    assert plan.schema_version == "pypmxvmd-motion-repair-plan/v1"
    assert [item.category for item in plan.candidates] == [
        "root_chain",
        "name_mapping",
        "leg_ik",
        "leg_ik",
    ]
    root = _candidate(plan, "root-chain:standard-center-groove")
    mapping = _candidate(plan, "name-map:センター")
    legs = [item for item in plan.candidates if item.category == "leg_ik"]
    assert root.status == "proposed"
    assert root.dependencies == ()
    assert mapping.status == "blocked"
    assert mapping.blocked_reason is not None
    assert mapping.edits[0].after is None
    assert "root-chain:standard-center-groove" in mapping.conflicts
    assert all(item.status == "proposed" for item in legs)
    assert all(item.dependencies == () and item.conflicts == () for item in legs)
    assert all("ik_links" not in edit.field_path for edit in root.edits)
    assert all("ik_links" in edit.field_path for item in legs for edit in item.edits)
    root_edits = {edit.field_path: edit for edit in root.edits}
    assert root_edits["bones[add:センター].deform_layer"].after == 0
    assert root_edits["bones[add:グルーブ].deform_layer"].after == 0
    shifted_layers = {
        edit.field_path: edit
        for edit in root.edits
        if edit.field_path.endswith(".deform_layer")
        and not edit.field_path.startswith("bones[add:")
    }
    assert set(shifted_layers) == {
        f"bones[{index}].deform_layer" for index in range(1, len(model.bones))
    }
    assert all(edit.before == 0 and edit.after == 1 for edit in shifted_layers.values())
    assert not any(
        edit.after == "全ての親"
        for item in plan.candidates
        for edit in item.edits
        if item.category == "name_mapping"
    )
    explicit_edit = replace(mapping.edits[0], after="腰")
    caller_copy = replace(
        mapping,
        status="proposed",
        confidence="low",
        edits=(explicit_edit,),
        blocked_reason=None,
    )
    assert caller_copy.edits[0].after == "腰"
    assert mapping.edits[0].after is None
    assert [bone.to_list() for bone in model.bones] == [
        bone.to_list() for bone in model_before.bones
    ]
    assert [frame.to_list() for frame in motion.bone_frames] == [
        frame.to_list() for frame in motion_before.bone_frames
    ]


def test_plan_is_immutable_json_serializable_and_deterministic() -> None:
    model = _repair_model()
    report = pypmxvmd.diagnose_pmx_motion(model, _repair_motion())

    first = pypmxvmd.propose_pmx_motion_repairs(model, report)
    second = pypmxvmd.propose_pmx_motion_repairs(model, report)
    encoded = json.loads(json.dumps(first.to_dict(), ensure_ascii=False))

    assert first == second
    assert first.plan_id == second.plan_id
    assert encoded["candidates"][0]["edits"]
    assert encoded["candidates"][0]["source_guards"][0]["file_format"] == "pmx"
    with pytest.raises(FrozenInstanceError):
        first.dry_run = False  # type: ignore[misc]


def test_healthy_root_and_unlimited_ik_need_no_candidates() -> None:
    model = _repair_model(include_center=True, limited=False)
    report = pypmxvmd.diagnose_pmx_motion(model, _repair_motion())

    plan = pypmxvmd.propose_pmx_motion_repairs(model, report)

    assert report.ready is True
    assert plan.candidates == ()


def test_missing_body_anchor_blocks_root_chain_but_not_other_candidates() -> None:
    model = _repair_model(include_anchor=False)
    report = pypmxvmd.diagnose_pmx_motion(model, _repair_motion())

    plan = pypmxvmd.propose_pmx_motion_repairs(model, report)

    root = _candidate(plan, "root-chain:standard-center-groove")
    mapping = _candidate(plan, "name-map:センター")
    assert root.status == "blocked"
    assert "body anchor" in (root.blocked_reason or "")
    assert root.edits == ()
    assert mapping.status == "blocked"
    assert len([item for item in plan.candidates if item.category == "leg_ik"]) == 2


def test_disconnected_existing_center_is_explicitly_unrepairable() -> None:
    model = _repair_model(include_center=True, limited=False)
    waist = next(bone for bone in model.bones if bone.name_jp == "腰")
    waist.parent_index = 0
    assert model.validate()
    report = pypmxvmd.diagnose_pmx_motion(model, _repair_motion())

    plan = pypmxvmd.propose_pmx_motion_repairs(model, report)

    root = _candidate(plan, "root-chain:standard-center-groove")
    assert root.status == "unrepairable"
    assert root.unrepairable_reason is not None
    assert root.edits == ()


def test_leg_ik_candidate_is_blocked_without_motion_keys() -> None:
    model = _repair_model(include_center=True)
    report = pypmxvmd.diagnose_pmx_motion(
        model,
        _repair_motion(include_ik_keys=False),
    )

    plan = pypmxvmd.propose_pmx_motion_repairs(model, report)

    legs = [item for item in plan.candidates if item.category == "leg_ik"]
    assert len(legs) == 2
    assert all(item.status == "blocked" for item in legs)
    assert all(item.blocked_reason for item in legs)


def test_path_hash_guard_rejects_a_stale_diagnostic(tmp_path: Path) -> None:
    model_path = tmp_path / "model.pmx"
    motion_path = tmp_path / "motion.vmd"
    pypmxvmd.save_pmx(_repair_model(), model_path)
    pypmxvmd.save_vmd(_repair_motion(), motion_path)
    report = pypmxvmd.diagnose_pmx_motion(model_path, motion_path)
    original = model_path.read_bytes()
    model_path.write_bytes(original + b"stale")

    with pytest.raises(ValueError, match="hash"):
        pypmxvmd.propose_pmx_motion_repairs(model_path, report)

    with pytest.raises(ValueError, match="path-backed"):
        pypmxvmd.propose_pmx_motion_repairs(_repair_model(), report)


def test_selects_root_and_leg_candidates_as_an_independent_combination() -> None:
    model = _repair_model()
    report = pypmxvmd.diagnose_pmx_motion(model, _repair_motion())
    plan = pypmxvmd.propose_pmx_motion_repairs(model, report)
    root = _candidate(plan, "root-chain:standard-center-groove")
    legs = tuple(item for item in plan.candidates if item.category == "leg_ik")

    selection = pypmxvmd.select_pmx_motion_repairs(
        model,
        plan,
        _selection_request(plan, *reversed(legs), root),
    )
    encoded = json.loads(json.dumps(selection.to_dict(), ensure_ascii=False))

    assert selection.candidate_ids == (
        root.candidate_id,
        legs[0].candidate_id,
        legs[1].candidate_id,
    )
    assert selection.schema_version == "pypmxvmd-motion-repair-selection/v1"
    assert encoded["selected_candidates"][0]["category"] == "root_chain"


def test_explicit_safe_name_mapping_can_resolve_blocked_candidate() -> None:
    model = _repair_model(include_mapping_target=True, limited=False)
    model_before = deepcopy(model)
    report = pypmxvmd.diagnose_pmx_motion(model, _repair_motion())
    plan = pypmxvmd.propose_pmx_motion_repairs(model, report)
    mapping = _candidate(plan, "name-map:センター")
    edited = pypmxvmd.edit_pmx_motion_repair_candidate(
        mapping,
        (
            pypmxvmd.PmxMotionRepairEditOverride(
                mapping.edits[0].field_path,
                "移動親",
            ),
        ),
    )

    selection = pypmxvmd.select_pmx_motion_repairs(
        model,
        plan,
        _selection_request(plan, edited),
    )

    assert selection.selected_candidates[0].status == "proposed"
    assert selection.selected_candidates[0].blocked_reason is None
    assert mapping.status == "blocked"
    assert [bone.to_list() for bone in model.bones] == [
        bone.to_list() for bone in model_before.bones
    ]


def test_center_to_global_parent_mapping_is_rejected_even_when_explicit() -> None:
    model = _repair_model(limited=False)
    report = pypmxvmd.diagnose_pmx_motion(model, _repair_motion())
    plan = pypmxvmd.propose_pmx_motion_repairs(model, report)
    mapping = _candidate(plan, "name-map:センター")
    edited = pypmxvmd.edit_pmx_motion_repair_candidate(
        mapping,
        (
            pypmxvmd.PmxMotionRepairEditOverride(
                mapping.edits[0].field_path,
                "全ての親",
            ),
        ),
    )

    with pytest.raises(pypmxvmd.PmxPlanError, match="IK descendants"):
        pypmxvmd.select_pmx_motion_repairs(
            model,
            plan,
            _selection_request(plan, edited),
        )


def test_root_and_mapping_candidates_conflict_before_selection() -> None:
    model = _repair_model(include_mapping_target=True, limited=False)
    report = pypmxvmd.diagnose_pmx_motion(model, _repair_motion())
    plan = pypmxvmd.propose_pmx_motion_repairs(model, report)
    root = _candidate(plan, "root-chain:standard-center-groove")
    mapping = _candidate(plan, "name-map:センター")
    edited = pypmxvmd.edit_pmx_motion_repair_candidate(
        mapping,
        (
            pypmxvmd.PmxMotionRepairEditOverride(
                mapping.edits[0].field_path,
                "移動親",
            ),
        ),
    )

    with pytest.raises(pypmxvmd.PmxPlanError, match="conflicts"):
        pypmxvmd.select_pmx_motion_repairs(
            model,
            plan,
            _selection_request(plan, root, edited),
        )


def test_selection_rejects_missing_dependencies_and_protected_edits() -> None:
    model = _repair_model()
    report = pypmxvmd.diagnose_pmx_motion(model, _repair_motion())
    plan = pypmxvmd.propose_pmx_motion_repairs(model, report)
    leg = next(item for item in plan.candidates if item.category == "leg_ik")
    dependent_leg = replace(
        leg,
        dependencies=("root-chain:standard-center-groove",),
    )
    dependent_plan = _replace_plan_candidates(
        plan,
        tuple(
            dependent_leg if item.candidate_id == leg.candidate_id else item
            for item in plan.candidates
        ),
    )

    with pytest.raises(pypmxvmd.PmxPlanError, match="missing dependencies"):
        pypmxvmd.select_pmx_motion_repairs(
            model,
            dependent_plan,
            _selection_request(dependent_plan, dependent_leg),
        )

    tampered = replace(leg, confidence="high")
    with pytest.raises(pypmxvmd.PmxPlanError, match="protected metadata"):
        pypmxvmd.select_pmx_motion_repairs(
            model,
            plan,
            _selection_request(plan, tampered),
        )


def test_selection_rejects_tampered_root_deform_layers() -> None:
    model = _repair_model()
    report = pypmxvmd.diagnose_pmx_motion(model, _repair_motion())
    plan = pypmxvmd.propose_pmx_motion_repairs(model, report)
    root = _candidate(plan, "root-chain:standard-center-groove")
    layer_edit = next(
        edit for edit in root.edits if edit.field_path == "bones[1].deform_layer"
    )
    tampered = replace(
        root,
        edits=tuple(
            replace(edit, after=0) if edit is layer_edit else edit
            for edit in root.edits
        ),
    )

    with pytest.raises(pypmxvmd.PmxPlanError, match="deform-layer shifts"):
        pypmxvmd.select_pmx_motion_repairs(
            model,
            plan,
            _selection_request(plan, tampered),
        )


def test_selection_rejects_stale_plan_identity_and_model_field() -> None:
    model = _repair_model()
    report = pypmxvmd.diagnose_pmx_motion(model, _repair_motion())
    plan = pypmxvmd.propose_pmx_motion_repairs(model, report)
    root = _candidate(plan, "root-chain:standard-center-groove")
    stale_request = pypmxvmd.PmxMotionRepairSelectionRequest(
        "different-plan",
        plan.diagnostic_fingerprint,
        (root,),
    )

    with pytest.raises(pypmxvmd.PmxPlanStaleError, match="plan_id"):
        pypmxvmd.select_pmx_motion_repairs(model, plan, stale_request)

    changed_plan = replace(
        plan,
        candidates=tuple(
            replace(item, confidence="high") if item is root else item
            for item in plan.candidates
        ),
    )
    with pytest.raises(pypmxvmd.PmxPlanStaleError, match="plan content"):
        pypmxvmd.select_pmx_motion_repairs(
            model,
            changed_plan,
            _selection_request(changed_plan, root),
        )

    waist = next(bone for bone in model.bones if bone.name_jp == "腰")
    waist.parent_index = -1
    assert model.validate()
    with pytest.raises(pypmxvmd.PmxPlanStaleError, match="parent changed"):
        pypmxvmd.select_pmx_motion_repairs(
            model,
            plan,
            _selection_request(plan, root),
        )


def test_selection_rechecks_both_path_source_hashes(tmp_path: Path) -> None:
    model_path = tmp_path / "model.pmx"
    motion_path = tmp_path / "motion.vmd"
    pypmxvmd.save_pmx(_repair_model(), model_path)
    pypmxvmd.save_vmd(_repair_motion(), motion_path)
    report = pypmxvmd.diagnose_pmx_motion(model_path, motion_path)
    plan = pypmxvmd.propose_pmx_motion_repairs(model_path, report)
    root = _candidate(plan, "root-chain:standard-center-groove")
    motion_path.write_bytes(motion_path.read_bytes() + b"stale")

    with pytest.raises(pypmxvmd.PmxPlanStaleError, match="vmd source hash"):
        pypmxvmd.select_pmx_motion_repairs(
            model_path,
            plan,
            _selection_request(plan, root),
        )


def test_edit_helper_rejects_unknown_or_duplicate_paths() -> None:
    model = _repair_model()
    report = pypmxvmd.diagnose_pmx_motion(model, _repair_motion())
    plan = pypmxvmd.propose_pmx_motion_repairs(model, report)
    mapping = _candidate(plan, "name-map:センター")

    with pytest.raises(ValueError, match="unknown"):
        pypmxvmd.edit_pmx_motion_repair_candidate(
            mapping,
            (pypmxvmd.PmxMotionRepairEditOverride("unknown", "移動親"),),
        )
    override = pypmxvmd.PmxMotionRepairEditOverride(
        mapping.edits[0].field_path,
        "移動親",
    )
    with pytest.raises(ValueError, match="duplicate"):
        pypmxvmd.edit_pmx_motion_repair_candidate(
            mapping,
            (override, override),
        )


def test_public_types_and_invalid_arguments_fail_fast() -> None:
    assert propose_pmx_motion_repairs is pypmxvmd.propose_pmx_motion_repairs
    assert "propose_pmx_motion_repairs" in pypmxvmd.__all__
    assert "PmxMotionRepairPlan" in pypmxvmd.__all__
    assert "select_pmx_motion_repairs" in pypmxvmd.__all__
    assert "PmxMotionRepairSelection" in pypmxvmd.__all__
    assert "apply_pmx_motion_repairs" in pypmxvmd.__all__
    assert "PmxMotionRepairApplyRequest" in pypmxvmd.__all__
    assert "PmxMotionRepairApplyResult" in pypmxvmd.__all__
    assert isinstance(
        pypmxvmd.PmxMotionRepairConfig(),
        pypmxvmd.PmxMotionRepairConfig,
    )
    with pytest.raises(ValueError, match="body_anchor_names"):
        pypmxvmd.PmxMotionRepairConfig(body_anchor_names=())
    with pytest.raises(TypeError, match="PmxMotionDiagnosticReport"):
        pypmxvmd.propose_pmx_motion_repairs(
            _repair_model(),
            cast(pypmxvmd.PmxMotionDiagnosticReport, 0),
        )
    report = pypmxvmd.diagnose_pmx_motion(_repair_model(), _repair_motion())
    with pytest.raises(TypeError, match="PmxMotionRepairConfig"):
        pypmxvmd.propose_pmx_motion_repairs(
            _repair_model(),
            report,
            cast(pypmxvmd.PmxMotionRepairConfig, 0),
        )


def _path_repair_selection(
    tmp_path: Path,
    *,
    include_mapping_target: bool = False,
    limited: bool = True,
) -> tuple[
    Path,
    Path,
    pypmxvmd.PmxMotionRepairPlan,
    pypmxvmd.PmxMotionRepairSelection,
]:
    model_path = tmp_path / "source.pmx"
    motion_path = tmp_path / "source.vmd"
    pypmxvmd.save_pmx(
        _repair_model(
            include_mapping_target=include_mapping_target,
            limited=limited,
        ),
        model_path,
    )
    pypmxvmd.save_vmd(_repair_motion(), motion_path)
    report = pypmxvmd.diagnose_pmx_motion(model_path, motion_path)
    plan = pypmxvmd.propose_pmx_motion_repairs(model_path, report)
    selected = tuple(
        item for item in plan.candidates if item.category in {"root_chain", "leg_ik"}
    )
    selection = pypmxvmd.select_pmx_motion_repairs(
        model_path,
        plan,
        _selection_request(plan, *selected),
    )
    return model_path, motion_path, plan, selection


def _group_nested_repair_selection(
    tmp_path: Path,
    *,
    bone_count: int | None = None,
) -> tuple[
    Path,
    Path,
    pypmxvmd.PmxMotionRepairPlan,
    pypmxvmd.PmxMotionRepairSelection,
]:
    model = _repair_model()
    if bone_count is not None:
        while len(model.bones) < bone_count:
            model.bones.append(PmxBone(name_jp=f"補助{len(model.bones)}"))
    model.morphs = [
        PmxMorph(
            name_jp="骨変形",
            morph_type=MorphType.BONE,
            items=[PmxMorphItemBone(0)],
        ),
        PmxMorph(
            name_jp="下位グループ",
            morph_type=MorphType.GROUP,
            items=[PmxMorphItemGroup(0, 1.0)],
        ),
        PmxMorph(
            name_jp="上位グループ",
            morph_type=MorphType.GROUP,
            items=[PmxMorphItemGroup(0, -1.0)],
        ),
    ]
    model_path = tmp_path / "group-nested-source.pmx"
    motion_path = tmp_path / "source.vmd"
    pypmxvmd.save_pmx(model, model_path)
    pypmxvmd.save_vmd(_repair_motion(), motion_path)

    document = pypmxvmd.load_pmx_document(model_path)
    span = document.record_span_for("morphs[2]")
    data = bytearray(document.source_bytes)
    offset = span.start_offset
    for _ in range(2):
        size = struct.unpack_from("<i", data, offset)[0]
        offset += 4 + size
    offset += 2 + 4
    index_format = {1: "<b", 2: "<h", 4: "<i"}[document.model.header.morph_index_size]
    assert struct.unpack_from(index_format, data, offset)[0] == 0
    struct.pack_into(index_format, data, offset, 1)
    model_path.write_bytes(data)

    report = pypmxvmd.diagnose_pmx_motion(model_path, motion_path)
    plan = pypmxvmd.propose_pmx_motion_repairs(model_path, report)
    selected = tuple(
        item for item in plan.candidates if item.category in {"root_chain", "leg_ik"}
    )
    selection = pypmxvmd.select_pmx_motion_repairs(
        model_path,
        plan,
        _selection_request(plan, *selected),
    )
    return model_path, motion_path, plan, selection


def test_apply_creates_verified_root_and_leg_repair_at_new_path(
    tmp_path: Path,
) -> None:
    model_path, motion_path, plan, selection = _path_repair_selection(tmp_path)
    output_path = tmp_path / "repaired.pmx"
    model_hash = hashlib.sha256(model_path.read_bytes()).hexdigest()
    motion_hash = hashlib.sha256(motion_path.read_bytes()).hexdigest()
    request = pypmxvmd.PmxMotionRepairApplyRequest(
        selection.selection_id,
        plan.plan_id,
        plan.diagnostic_fingerprint,
        str(output_path),
    )
    assert request.schema_version == "pypmxvmd-motion-repair-apply-request/v1"

    result = pypmxvmd.apply_pmx_motion_repairs(
        model_path,
        plan,
        selection,
        request,
    )
    encoded = json.loads(json.dumps(result.to_dict(), ensure_ascii=False))
    repaired = pypmxvmd.load_pmx(output_path)
    names = {bone.name_jp: index for index, bone in enumerate(repaired.bones)}

    assert result.schema_version == "pypmxvmd-motion-repair-apply-result/v1"
    assert result.strict_reparse is True
    assert result.source_hashes_verified is True
    assert result.write_mode == "canonical"
    assert result.output_sha256 == hashlib.sha256(output_path.read_bytes()).hexdigest()
    assert result.output_size == output_path.stat().st_size
    assert len(result.pmx_edits) == sum(
        len(candidate.edits) for candidate in selection.selected_candidates
    )
    assert result.runtime_name_mappings == ()
    assert encoded["pmx_edits"][0]["candidate_id"] == selection.candidate_ids[0]
    assert repaired.bones[names["センター"]].parent_index == names["全ての親"]
    assert repaired.bones[names["グルーブ"]].parent_index == names["センター"]
    assert repaired.bones[names["腰"]].parent_index == names["グルーブ"]
    assert repaired.bones[names["センター"]].deform_layer == 0
    assert repaired.bones[names["グルーブ"]].deform_layer == 0
    assert all(bone.deform_layer == 1 for bone in repaired.bones[1:-2])
    for bone_index in range(len(repaired.bones)):
        _assert_parent_runtime_order(repaired, bone_index)
    for side in ("左", "右"):
        controller = repaired.bones[names[f"{side}足ＩＫ"]]
        assert controller.parent_index == names["全ての親"]
        assert controller.ik_links[1].has_limits is False
        assert controller.ik_links[1].limit_min is None
        assert controller.ik_links[1].limit_max is None
    assert hashlib.sha256(model_path.read_bytes()).hexdigest() == model_hash
    assert hashlib.sha256(motion_path.read_bytes()).hexdigest() == motion_hash
    with pytest.raises(FrozenInstanceError):
        result.output_path = "changed.pmx"  # type: ignore[misc]


def test_apply_preserves_existing_group_nested_morph_outside_bone_section(
    tmp_path: Path,
) -> None:
    model_path, motion_path, plan, selection = _group_nested_repair_selection(tmp_path)
    output_path = tmp_path / "source-preserved.pmx"
    source_document = pypmxvmd.load_pmx_document(model_path)
    source_hash = hashlib.sha256(model_path.read_bytes()).hexdigest()
    motion_hash = hashlib.sha256(motion_path.read_bytes()).hexdigest()

    result = pypmxvmd.apply_pmx_motion_repairs(
        model_path,
        plan,
        selection,
        pypmxvmd.PmxMotionRepairApplyRequest(
            selection.selection_id,
            plan.plan_id,
            plan.diagnostic_fingerprint,
            str(output_path),
        ),
    )

    output_document = pypmxvmd.load_pmx_document(output_path)
    source_section = next(
        item for item in source_document.report.sections if item.name == "bones"
    )
    output_section = next(
        item for item in output_document.report.sections if item.name == "bones"
    )
    names = {
        bone.name_jp: index for index, bone in enumerate(output_document.model.bones)
    }

    assert result.write_mode == "source-preserved-bone-section"
    assert result.preserved_source_validation_issues == (
        "Invalid PMX field morphs[2].items[0].morph_index: "
        "expected non-group morph target, actual=1",
    )
    assert output_document.source_bytes[: source_section.start_offset] == (
        source_document.source_bytes[: source_section.start_offset]
    )
    assert output_document.source_bytes[output_section.end_offset :] == (
        source_document.source_bytes[source_section.end_offset :]
    )
    assert output_document.model.morphs == source_document.model.morphs
    assert (
        output_document.model.bones[names["センター"]].parent_index == names["全ての親"]
    )
    assert (
        output_document.model.bones[names["グルーブ"]].parent_index == names["センター"]
    )
    assert output_document.model.bones[names["腰"]].parent_index == names["グルーブ"]
    assert output_document.model.bones[names["センター"]].deform_layer == 0
    assert output_document.model.bones[names["グルーブ"]].deform_layer == 0
    assert all(bone.deform_layer == 1 for bone in output_document.model.bones[1:-2])
    for bone_index in range(len(output_document.model.bones)):
        _assert_parent_runtime_order(output_document.model, bone_index)
    for side in ("左", "右"):
        assert (
            not output_document.model.bones[names[f"{side}足ＩＫ"]]
            .ik_links[1]
            .has_limits
        )
    with pytest.raises(
        pypmxvmd.PmxValidationError,
        match="non-group morph target",
    ):
        output_document.model.validate()
    assert hashlib.sha256(model_path.read_bytes()).hexdigest() == source_hash
    assert hashlib.sha256(motion_path.read_bytes()).hexdigest() == motion_hash


def test_source_preserved_apply_rejects_bone_index_width_change(
    tmp_path: Path,
) -> None:
    model_path, _, plan, selection = _group_nested_repair_selection(
        tmp_path,
        bone_count=127,
    )
    assert pypmxvmd.load_pmx(model_path).header.bone_index_size == 1
    output_path = tmp_path / "too-many-bones.pmx"

    with pytest.raises(
        pypmxvmd.PmxTransactionError,
        match="wider Bone index",
    ):
        pypmxvmd.apply_pmx_motion_repairs(
            model_path,
            plan,
            selection,
            pypmxvmd.PmxMotionRepairApplyRequest(
                selection.selection_id,
                plan.plan_id,
                plan.diagnostic_fingerprint,
                str(output_path),
            ),
        )

    assert not output_path.exists()


def test_apply_returns_explicit_runtime_mapping_without_writing_vmd(
    tmp_path: Path,
) -> None:
    model_path = tmp_path / "source.pmx"
    motion_path = tmp_path / "source.vmd"
    pypmxvmd.save_pmx(
        _repair_model(include_mapping_target=True, limited=False),
        model_path,
    )
    pypmxvmd.save_vmd(_repair_motion(), motion_path)
    motion_before = motion_path.read_bytes()
    report = pypmxvmd.diagnose_pmx_motion(model_path, motion_path)
    plan = pypmxvmd.propose_pmx_motion_repairs(model_path, report)
    mapping = _candidate(plan, "name-map:センター")
    edited = pypmxvmd.edit_pmx_motion_repair_candidate(
        mapping,
        (
            pypmxvmd.PmxMotionRepairEditOverride(
                mapping.edits[0].field_path,
                "移動親",
            ),
        ),
    )
    selection = pypmxvmd.select_pmx_motion_repairs(
        model_path,
        plan,
        _selection_request(plan, edited),
    )
    output_path = tmp_path / "mapping.pmx"

    result = pypmxvmd.apply_pmx_motion_repairs(
        model_path,
        plan,
        selection,
        pypmxvmd.PmxMotionRepairApplyRequest(
            selection.selection_id,
            plan.plan_id,
            plan.diagnostic_fingerprint,
            str(output_path),
        ),
    )

    assert result.pmx_edits == ()
    assert result.runtime_name_mappings == (
        pypmxvmd.PmxMotionRepairNameMapping(
            "name-map:センター",
            "センター",
            "移動親",
        ),
    )
    assert motion_path.read_bytes() == motion_before
    assert pypmxvmd.load_pmx(output_path).validate()


def test_apply_rejects_source_existing_and_non_pmx_output_paths(
    tmp_path: Path,
) -> None:
    model_path, _, plan, selection = _path_repair_selection(tmp_path)

    def apply_to(output: Path) -> None:
        pypmxvmd.apply_pmx_motion_repairs(
            model_path,
            plan,
            selection,
            pypmxvmd.PmxMotionRepairApplyRequest(
                selection.selection_id,
                plan.plan_id,
                plan.diagnostic_fingerprint,
                str(output),
            ),
        )

    source_before = model_path.read_bytes()
    with pytest.raises(pypmxvmd.PmxPlanError, match="source asset"):
        apply_to(model_path)
    existing = tmp_path / "existing.pmx"
    existing.write_bytes(b"caller-owned")
    with pytest.raises(pypmxvmd.PmxPlanError, match="already exist"):
        apply_to(existing)
    with pytest.raises(pypmxvmd.PmxPlanError, match=".pmx suffix"):
        apply_to(tmp_path / "output.vmd")
    assert model_path.read_bytes() == source_before
    assert existing.read_bytes() == b"caller-owned"


def test_apply_rejects_stale_selection_and_changed_sources(tmp_path: Path) -> None:
    model_path, motion_path, plan, selection = _path_repair_selection(tmp_path)
    stale = replace(selection, selection_id="stale-selection")
    stale_output = tmp_path / "stale-selection.pmx"

    with pytest.raises(pypmxvmd.PmxPlanStaleError, match="selection content"):
        pypmxvmd.apply_pmx_motion_repairs(
            model_path,
            plan,
            stale,
            pypmxvmd.PmxMotionRepairApplyRequest(
                stale.selection_id,
                plan.plan_id,
                plan.diagnostic_fingerprint,
                str(stale_output),
            ),
        )
    assert not stale_output.exists()

    motion_path.write_bytes(motion_path.read_bytes() + b"changed")
    changed_output = tmp_path / "changed-source.pmx"
    with pytest.raises(pypmxvmd.PmxPlanStaleError, match="vmd source hash"):
        pypmxvmd.apply_pmx_motion_repairs(
            model_path,
            plan,
            selection,
            pypmxvmd.PmxMotionRepairApplyRequest(
                selection.selection_id,
                plan.plan_id,
                plan.diagnostic_fingerprint,
                str(changed_output),
            ),
        )
    assert not changed_output.exists()


@pytest.mark.parametrize(
    ("changed_field", "expected_message"),
    [
        ("selection_id", "selection_id"),
        ("plan_id", "plan_id"),
        ("diagnostic_fingerprint", "fingerprint"),
        ("schema_version", "schema_version"),
    ],
)
def test_apply_rejects_changed_request_identity_before_output(
    tmp_path: Path,
    changed_field: str,
    expected_message: str,
) -> None:
    model_path, _, plan, selection = _path_repair_selection(tmp_path)
    output_path = tmp_path / "identity.pmx"
    request = pypmxvmd.PmxMotionRepairApplyRequest(
        selection.selection_id,
        plan.plan_id,
        plan.diagnostic_fingerprint,
        str(output_path),
    )
    if changed_field == "selection_id":
        request = replace(request, selection_id="changed")
    elif changed_field == "plan_id":
        request = replace(request, plan_id="changed")
    elif changed_field == "diagnostic_fingerprint":
        request = replace(request, diagnostic_fingerprint="changed")
    else:
        request = replace(request, schema_version="changed")

    with pytest.raises(pypmxvmd.PmxPlanStaleError, match=expected_message):
        pypmxvmd.apply_pmx_motion_repairs(model_path, plan, selection, request)
    assert not output_path.exists()


def test_apply_removes_output_when_source_guard_changes_after_publish(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model_path, _, plan, selection = _path_repair_selection(tmp_path)
    output_path = tmp_path / "post-publish-stale.pmx"
    original_verify = motion_repair_module._verify_selection_sources
    call_count = 0

    def fail_third_check(current_plan: pypmxvmd.PmxMotionRepairPlan) -> None:
        nonlocal call_count
        call_count += 1
        if call_count == 3:
            raise pypmxvmd.PmxPlanStaleError("simulated post-publish source change")
        original_verify(current_plan)

    monkeypatch.setattr(
        motion_repair_module,
        "_verify_selection_sources",
        fail_third_check,
    )
    with pytest.raises(pypmxvmd.PmxPlanStaleError, match="post-publish"):
        pypmxvmd.apply_pmx_motion_repairs(
            model_path,
            plan,
            selection,
            pypmxvmd.PmxMotionRepairApplyRequest(
                selection.selection_id,
                plan.plan_id,
                plan.diagnostic_fingerprint,
                str(output_path),
            ),
        )
    assert call_count == 3
    assert not output_path.exists()


def test_apply_publish_failure_removes_owned_temporary_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model_path, motion_path, plan, selection = _path_repair_selection(tmp_path)
    output_path = tmp_path / "publish-failure.pmx"
    model_before = model_path.read_bytes()
    motion_before = motion_path.read_bytes()

    def fail_link(source: Path, target: Path) -> None:
        del source, target
        raise OSError("simulated publish failure")

    monkeypatch.setattr("pypmxvmd.common.pmx.motion_repair.os.link", fail_link)
    with pytest.raises(pypmxvmd.PmxPlanError, match="publish failed"):
        pypmxvmd.apply_pmx_motion_repairs(
            model_path,
            plan,
            selection,
            pypmxvmd.PmxMotionRepairApplyRequest(
                selection.selection_id,
                plan.plan_id,
                plan.diagnostic_fingerprint,
                str(output_path),
            ),
        )

    assert not output_path.exists()
    assert not tuple(tmp_path.glob(f".{output_path.name}.*.tmp"))
    assert model_path.read_bytes() == model_before
    assert motion_path.read_bytes() == motion_before
