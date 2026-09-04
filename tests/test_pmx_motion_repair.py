"""Contracts for read-only PMX/VMD motion repair candidates."""

import json
from copy import deepcopy
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from typing import cast

import pytest

import pypmxvmd
from pypmxvmd.common.models.pmx import (
    BoneFlags,
    PmxBone,
    PmxBoneIkLink,
    PmxHeader,
    PmxModel,
)
from pypmxvmd.common.models.vmd import VmdBoneFrame, VmdHeader, VmdMotion
from pypmxvmd.common.pmx import propose_pmx_motion_repairs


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


def test_public_types_and_invalid_arguments_fail_fast() -> None:
    assert propose_pmx_motion_repairs is pypmxvmd.propose_pmx_motion_repairs
    assert "propose_pmx_motion_repairs" in pypmxvmd.__all__
    assert "PmxMotionRepairPlan" in pypmxvmd.__all__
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
