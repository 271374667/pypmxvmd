"""Synthetic contracts for read-only PMX/VMD motion diagnostics."""

import hashlib
import json
from copy import deepcopy
from pathlib import Path
from typing import cast

import pytest

import pypmxvmd
from pypmxvmd.common.models.pmx import (
    BoneFlags,
    PmxBone,
    PmxBoneIkLink,
    PmxFrame,
    PmxFrameItem,
    PmxHeader,
    PmxModel,
)
from pypmxvmd.common.models.vmd import (
    VmdBoneFrame,
    VmdHeader,
    VmdIkBone,
    VmdIkFrame,
    VmdMotion,
)


def _control_flags(*, ik: bool = False) -> BoneFlags:
    return BoneFlags(
        rotateable=True,
        translateable=True,
        visible=True,
        enabled=True,
        ik=ik,
    )


def _diagnostic_model(
    *, include_center: bool = True, upper_leg_limited: bool = False
) -> PmxModel:
    model = PmxModel()
    model.header = PmxHeader(version=2.0, name_jp="合成診断モデル")
    model.bones = [
        PmxBone(
            name_jp="全ての親",
            parent_index=-1,
            bone_flags=_control_flags(),
        )
    ]
    parent = 0
    if include_center:
        model.bones.extend(
            [
                PmxBone(
                    name_jp="センター",
                    parent_index=0,
                    bone_flags=_control_flags(),
                ),
                PmxBone(
                    name_jp="グルーブ",
                    parent_index=1,
                    bone_flags=_control_flags(),
                ),
            ]
        )
        parent = 2
    waist_index = len(model.bones)
    upper_leg_index = waist_index + 1
    knee_index = waist_index + 2
    ankle_index = waist_index + 3
    model.bones.extend(
        [
            PmxBone(name_jp="腰", parent_index=parent),
            PmxBone(name_jp="左足", parent_index=waist_index),
            PmxBone(name_jp="左ひざ", parent_index=upper_leg_index),
            PmxBone(name_jp="左足首", parent_index=knee_index),
            PmxBone(name_jp="左つま先", parent_index=ankle_index),
        ]
    )
    indices = {bone.name_jp: index for index, bone in enumerate(model.bones)}
    ik_parent_index = len(model.bones)
    model.bones.append(
        PmxBone(
            name_jp="左足IK親",
            parent_index=0,
            bone_flags=_control_flags(),
        )
    )
    upper_leg_link = (
        PmxBoneIkLink(
            indices["左足"],
            limit_min=[-0.5, -0.25, -0.125],
            limit_max=[0.5, 0.25, 0.125],
        )
        if upper_leg_limited
        else PmxBoneIkLink(indices["左足"])
    )
    foot_ik_index = len(model.bones)
    model.bones.append(
        PmxBone(
            name_jp="左足ＩＫ",
            parent_index=ik_parent_index,
            bone_flags=_control_flags(ik=True),
            ik_target_index=indices["左足首"],
            ik_loop_count=40,
            ik_angle_limit=2.0,
            ik_links=[
                PmxBoneIkLink(
                    indices["左ひざ"],
                    limit_min=[-3.1415926, 0.0, 0.0],
                    limit_max=[-0.0087266, 0.0, 0.0],
                ),
                upper_leg_link,
            ],
        )
    )
    toe_ik_index = len(model.bones)
    model.bones.append(
        PmxBone(
            name_jp="左つま先ＩＫ",
            parent_index=foot_ik_index,
            bone_flags=_control_flags(ik=True),
            ik_target_index=indices["左つま先"],
            ik_loop_count=3,
            ik_angle_limit=4.0,
            ik_links=[PmxBoneIkLink(indices["左足首"])],
        )
    )
    model.frames = [
        PmxFrame(
            name_jp="Root",
            is_special=True,
            items=[PmxFrameItem(index=0)],
        ),
        PmxFrame(
            name_jp="ＩＫ",
            items=[
                PmxFrameItem(index=foot_ik_index),
                PmxFrameItem(index=toe_ik_index),
            ],
        ),
    ]
    assert model.validate()
    return model


def _diagnostic_motion(*, disabled: bool = False) -> VmdMotion:
    motion = VmdMotion()
    motion.header = VmdHeader(version=2, model_name="合成診断モーション")
    motion.bone_frames = [
        VmdBoneFrame(bone_name="全ての親", frame_number=0),
        VmdBoneFrame(bone_name="センター", frame_number=0),
        VmdBoneFrame(
            bone_name="センター",
            frame_number=10,
            position=[1.0, 2.0, 3.0],
            rotation=[1.0, 0.0, 0.0],
        ),
        VmdBoneFrame(bone_name="左足ＩＫ", frame_number=0),
        VmdBoneFrame(
            bone_name="左足ＩＫ",
            frame_number=10,
            position=[1.0, 0.5, 2.0],
        ),
        VmdBoneFrame(bone_name="左つま先ＩＫ", frame_number=0),
    ]
    motion.ik_frames = [
        VmdIkFrame(
            frame_number=0,
            display=True,
            ik_bones=[
                VmdIkBone("左足ＩＫ", True),
                VmdIkBone("左つま先ＩＫ", True),
            ],
        )
    ]
    if disabled:
        motion.ik_frames.append(
            VmdIkFrame(
                frame_number=10,
                display=False,
                ik_bones=[VmdIkBone("左足ＩＫ", False)],
            )
        )
    return motion


def _finding_codes(
    report: pypmxvmd.PmxMotionDiagnosticReport,
) -> set[str]:
    return {finding.code for finding in report.findings}


def test_diagnoses_mapped_center_root_and_preserves_inputs() -> None:
    model = _diagnostic_model()
    motion = _diagnostic_motion()
    model_before = deepcopy(model)
    motion_before = deepcopy(motion)

    report = pypmxvmd.diagnose_pmx_motion(model, motion)

    assert report.ready is True
    assert report.root_motion.active_track_names == ("センター",)
    assert report.root_motion.mapped_active_track_names == ("センター",)
    assert report.root_motion.unmapped_active_track_names == ()
    assert report.root_motion.body_root_motion_mapped is True
    center = next(
        item for item in report.root_motion.tracks if item.track.bone_name == "センター"
    )
    assert center.track.key_count == 2
    assert center.track.active_position_key_count == 1
    assert center.track.position_span == pytest.approx((1.0, 2.0, 3.0))
    assert [[bone.name_jp for bone in path] for path in center.body_paths] == [
        ["センター", "グルーブ", "腰"]
    ]
    assert "root_motion_mapped" in _finding_codes(report)
    assert [bone.to_list() for bone in model.bones] == [
        bone.to_list() for bone in model_before.bones
    ]
    assert [frame.to_list() for frame in motion.bone_frames] == [
        frame.to_list() for frame in motion_before.bone_frames
    ]
    assert (
        json.loads(json.dumps(report.to_dict(), ensure_ascii=False))["schema_version"]
        == "pypmxvmd-motion-diagnostic/v1"
    )


def test_missing_active_center_is_independent_from_valid_foot_ik() -> None:
    report = pypmxvmd.diagnose_pmx_motion(
        _diagnostic_model(include_center=False),
        _diagnostic_motion(),
    )

    assert report.ready is False
    assert report.root_motion.active_track_names == ("センター",)
    assert report.root_motion.mapped_active_track_names == ()
    assert report.root_motion.unmapped_active_track_names == ("センター",)
    assert report.root_motion.body_root_motion_mapped is False
    assert report.name_mapping.active_missing_names == ("センター",)
    assert "active_root_track_unmapped" in _finding_codes(report)
    foot_ik = next(
        chain for chain in report.ik_chains if chain.controller.name_jp == "左足ＩＫ"
    )
    assert foot_ik.target is not None
    assert foot_ik.target.name_jp == "左足首"
    assert [link.bone.name_jp for link in foot_ik.links if link.bone] == [
        "左ひざ",
        "左足",
    ]
    assert foot_ik.display_frames == ("ＩＫ",)
    assert foot_ik.motion_key_count == 2
    assert foot_ik.ik_switch_states == (True,)


def test_mapped_center_disconnected_from_body_is_not_ready() -> None:
    model = _diagnostic_model()
    waist = next(bone for bone in model.bones if bone.name_jp == "腰")
    waist.parent_index = 0
    assert model.validate()

    report = pypmxvmd.diagnose_pmx_motion(model, _diagnostic_motion())

    assert report.ready is False
    assert report.root_motion.mapped_active_track_names == ("センター",)
    assert report.root_motion.body_root_motion_mapped is False
    finding = next(
        item
        for item in report.findings
        if item.code == "root_track_not_connected_to_body_anchor"
    )
    assert finding.severity == "error"
    assert finding.action_required is True


def test_upper_leg_limit_is_warning_not_an_automatic_repair() -> None:
    report = pypmxvmd.diagnose_pmx_motion(
        _diagnostic_model(upper_leg_limited=True),
        _diagnostic_motion(),
    )

    findings = [
        finding
        for finding in report.findings
        if finding.code == "leg_ik_upper_leg_link_limited"
    ]
    assert len(findings) == 1
    assert findings[0].severity == "warning"
    assert findings[0].action_required is False
    foot_ik = next(
        chain for chain in report.ik_chains if chain.controller.name_jp == "左足ＩＫ"
    )
    assert foot_ik.links[1].has_limits is True
    assert foot_ik.links[1].limit_min == pytest.approx((-0.5, -0.25, -0.125))
    assert foot_ik.links[1].limit_max == pytest.approx((0.5, 0.25, 0.125))


def test_vmd_display_and_ik_disable_keys_are_reported_as_state() -> None:
    report = pypmxvmd.diagnose_pmx_motion(
        _diagnostic_model(),
        _diagnostic_motion(disabled=True),
    )

    assert report.ready is True
    assert report.display_state.key_count == 2
    assert report.display_state.model_display_states == (False, True)
    assert report.display_state.visible_key_count == 1
    assert report.display_state.hidden_key_count == 1
    left_foot = next(
        item
        for item in report.display_state.ik_switches
        if item.bone_name == "左足ＩＫ"
    )
    assert left_foot.states == (False, True)
    assert left_foot.enabled_key_count == 1
    assert left_foot.disabled_key_count == 1
    assert {"model_hidden_by_motion", "ik_disabled_by_motion"} <= _finding_codes(report)


def test_path_inputs_record_hashes_and_public_types(tmp_path: Path) -> None:
    model_path = tmp_path / "diagnostic.pmx"
    motion_path = tmp_path / "diagnostic.vmd"
    pypmxvmd.save_pmx(_diagnostic_model(), model_path)
    pypmxvmd.save_vmd(_diagnostic_motion(), motion_path)
    model_before = model_path.read_bytes()
    motion_before = motion_path.read_bytes()

    report = pypmxvmd.diagnose_pmx_motion(model_path, motion_path)

    assert isinstance(report, pypmxvmd.PmxMotionDiagnosticReport)
    assert isinstance(
        pypmxvmd.PmxMotionDiagnosticConfig(),
        pypmxvmd.PmxMotionDiagnosticConfig,
    )
    assert report.model_source.path == str(model_path.resolve())
    assert report.model_source.size == len(model_before)
    assert report.model_source.sha256 == hashlib.sha256(model_before).hexdigest()
    assert report.motion_source.path == str(motion_path.resolve())
    assert report.motion_source.size == len(motion_before)
    assert report.motion_source.sha256 == hashlib.sha256(motion_before).hexdigest()
    assert model_path.read_bytes() == model_before
    assert motion_path.read_bytes() == motion_before


def test_diagnostic_config_rejects_invalid_values() -> None:
    with pytest.raises(ValueError, match="position_epsilon"):
        pypmxvmd.PmxMotionDiagnosticConfig(position_epsilon=-1.0)
    with pytest.raises(ValueError, match="position_epsilon"):
        pypmxvmd.PmxMotionDiagnosticConfig(position_epsilon=cast(float, "invalid"))
    with pytest.raises(ValueError, match="position_epsilon"):
        pypmxvmd.PmxMotionDiagnosticConfig(position_epsilon=True)
    with pytest.raises(ValueError, match="rotation_epsilon"):
        pypmxvmd.PmxMotionDiagnosticConfig(rotation_epsilon=float("inf"))
    with pytest.raises(ValueError, match="root_bone_names"):
        pypmxvmd.PmxMotionDiagnosticConfig(root_bone_names=("センター", "センター"))
    with pytest.raises(ValueError, match="root_bone_names"):
        pypmxvmd.PmxMotionDiagnosticConfig(
            root_bone_names=cast(tuple[str, ...], ["センター"])
        )
    with pytest.raises(ValueError, match="body_anchor_names"):
        pypmxvmd.PmxMotionDiagnosticConfig(body_anchor_names=())
    with pytest.raises(ValueError, match="leg_ik_names"):
        pypmxvmd.PmxMotionDiagnosticConfig(leg_ik_names=("",))


def test_diagnostic_rejects_wrong_config_type() -> None:
    with pytest.raises(TypeError, match="PmxMotionDiagnosticConfig"):
        pypmxvmd.diagnose_pmx_motion(
            _diagnostic_model(),
            _diagnostic_motion(),
            config=cast(pypmxvmd.PmxMotionDiagnosticConfig, 0),
        )
