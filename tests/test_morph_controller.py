"""验证高低层面部控制、视线校准、保护与过期模型。"""

from dataclasses import replace
from math import cos, pi, sin, sqrt
from pathlib import Path

import pytest

from pypmxvmd import (
    BlinkTiming,
    ExpressionError,
    ExpressionFallbackPolicy,
    ExpressionPreset,
    EyeBoneBinding,
    GazeReferencePose,
    MorphController,
    MorphControlPolicy,
    MorphControlPose,
    MorphPose,
    MorphRigProfile,
    VmdSection,
    VmdSourceChangedError,
    apply_vmd_edit,
    expression_profile_from_pmx,
    parse_vmd_document,
    save_pmx,
)
from pypmxvmd.common.models.pmx import BoneFlags, PmxBone, PmxModel, PmxMorph
from pypmxvmd.common.vmd.vmd_rotation import VmdRotation
from tests.fixtures.vmd_builder import VmdBuilder


@pytest.fixture
def face_model() -> PmxModel:
    """构造含独立眼皮、继承关系和嘴部控制的模型。"""
    model = PmxModel()
    model.header.name_jp = "face"
    model.bones = [
        PmxBone("head", position=[0, 10, 0]),
        PmxBone("both", position=[0, 10, 0], parent_index=0),
        PmxBone(
            "right-named",
            position=[1, 10, 0],
            parent_index=0,
            bone_flags=BoneFlags(rotateable=True, inherit_rot=True),
            inherit_parent_index=1,
            inherit_ratio=1.0,
        ),
        PmxBone("left-named", position=[-1, 10, 0], parent_index=0),
    ]
    model.morphs = [
        PmxMorph(name)
        for name in ("blink", "left", "right", "brow", "open", "close", "aa")
    ]
    return model


@pytest.fixture
def rig() -> MorphRigProfile:
    """指定经校准的侧别和口部绑定。"""
    return MorphRigProfile(
        head_bone="head",
        eye_bones=(
            EyeBoneBinding("both", "both"),
            EyeBoneBinding("right-named", "left"),
            EyeBoneBinding("left-named", "right", allow_translation=True),
        ),
        gaze_bones=("both",),
        left_lid=MorphPose({"left": 1}),
        right_lid=MorphPose({"right": 1}),
        both_lids=MorphPose({"blink": 1}),
        mouth_open=MorphPose({"open": 1}),
        mouth_closed=MorphPose({"close": 0.5}),
        visemes=(("aa", MorphPose({"aa": 1})),),
    )


def test_high_and_low_level_calls_share_the_same_keys(
    face_model: PmxModel, rig: MorphRigProfile
) -> None:
    """核对命名姿态、眨眼、口型与精确键的等价性。"""
    profile = expression_profile_from_pmx(face_model).with_preset(
        ExpressionPreset("笑容", MorphPose({"brow": 0.5}))
    )
    high = MorphController.from_pmx(face_model, rig=rig, expressions=profile)
    high.set_pose(
        MorphControlPose(expression="笑容", left_lid=0.25, mouth_open=0.5), frame=10
    )
    high.blink(12, timing=BlinkTiming(2, 1, 2))
    high.close_mouth(frame=18)
    high.mouth.set_viseme("aa", frame=19, strength=0.25)
    low = MorphController.from_pmx(face_model, rig=rig)
    low.expressions.set_morph_key("brow", 0.5, frame=10)
    low.eyes.set_lid_closure(frame=10, left=0.25)
    low.mouth.set_morph_key("open", 0.5, frame=10)
    for number, weight in enumerate((0.0, 0.5, 1.0, 1.0, 0.5, 0.0), start=12):
        low.eyes.set_lid_closure(frame=number, left=weight, right=weight)
    low.mouth.set_morph_key("open", 0, frame=18).set_morph_key("close", 0.5, frame=18)
    low.mouth.set_morph_key("aa", 0.25, frame=19)
    high_plan = high.plan(model_name="face")
    low_plan = low.plan(model_name="face")
    assert (
        high_plan.require_edit_plan().to_bytes()
        == low_plan.require_edit_plan().to_bytes()
    )
    document = parse_vmd_document(high_plan.require_edit_plan().to_bytes())
    assert {frame.morph_name for frame in document.read_morph_frames()} == {
        "brow",
        "left",
        "open",
        "close",
        "blink",
        "aa",
    }
    assert not document.read_bone_frames()


def test_gaze_respects_basis_inheritance_and_existing_bone_bytes(
    face_model: PmxModel, rig: MorphRigProfile
) -> None:
    """用头部局部、世界坐标和单眼补偿验证几何语义。"""
    old = VmdBuilder.build().replace(b"bone\0\xa5", b"both\0\xa5", 1)
    source = parse_vmd_document(old)
    controller = MorphController.from_pmx(face_model, rig=rig)
    controller.look_at((1, 0, -4), frame=9)
    controller.eyes.set_lid_closure(frame=9, left=0.6, right=0.6)
    motion = parse_vmd_document(controller.plan(source).require_edit_plan().to_bytes())
    (frame,) = motion.read_bone_frames()
    expected = (1 / sqrt(17), 0, -4 / sqrt(17))
    actual = VmdRotation.rotate(VmdRotation.unit(frame.rotation_xyzw), (0, 0, -1))
    assert actual == pytest.approx(expected, abs=1e-6)
    assert frame.position == source.read_bone_frames()[0].position
    assert frame.interpolation == VmdBuilder.interpolation
    assert motion.read_morph_frames()[0].morph_name == "blink"
    for section in (
        VmdSection.CAMERA,
        VmdSection.LIGHT,
        VmdSection.SHADOW,
        VmdSection.IK,
    ):
        assert motion.read_section_bytes(section) == source.read_section_bytes(section)

    head_q = (0, sin(0.3), 0, cos(0.3))
    x, y, z = VmdRotation.rotate(head_q, (1, 0, -4))
    world = MorphController.from_pmx(face_model, rig=rig)
    pose = GazeReferencePose(9, "world", (2, 4, 6), head_q)
    world.look_at((2 + x, 4 + y, 6 + z), frame=9, space="world", reference_pose=pose)
    world_q = (
        parse_vmd_document(world.plan().require_edit_plan().to_bytes())
        .read_bone_frames()[0]
        .rotation_xyzw
    )
    assert world_q == pytest.approx(frame.rotation_xyzw)

    individual = MorphController.from_pmx(
        face_model, rig=replace(rig, gaze_bones=("right-named",))
    )
    reference = GazeReferencePose(
        9, "head_local", inherited_rotations=(("both", head_q),)
    )
    individual.look_at((2, 0, -4), frame=9, reference_pose=reference)
    child = parse_vmd_document(
        individual.plan().require_edit_plan().to_bytes()
    ).read_bone_frames()[0]
    assert child.bone_name == "right-named"
    assert VmdRotation.rotate(
        VmdRotation.multiply(head_q, VmdRotation.unit(child.rotation_xyzw)), (0, 0, -1)
    ) == pytest.approx(expected, abs=1e-6)


def test_capability_failures_and_track_protection(
    face_model: PmxModel, rig: MorphRigProfile
) -> None:
    """默认拒绝混合计划的缺口，并支持显式保留原口型。"""
    initial = VmdBuilder.build(VmdBuilder.morph(b"open\0\xaa", 9, 0.75))
    source = parse_vmd_document(initial)
    controller = MorphController.from_pmx(face_model, rig=rig)
    controller.set_expression("brow", frame=9).set_mouth_open(0.25, frame=9)
    controller.eyes.set_offset("left-named", (1, 0, 0), frame=9)
    assert not controller.plan(source).publishable
    policy = MorphControlPolicy(
        allow_partial=True, protected_morph_tracks=frozenset({"open"})
    )
    result = controller.plan(source, policy=policy)
    assert result.publishable
    assert {item.code for item in result.diagnostics} == {
        "translation_unbound",
        "protected",
    }
    assert result.require_edit_plan().to_bytes() == VmdBuilder.build(
        VmdBuilder.morph(b"open\0\xaa", 9, 0.75),
        VmdBuilder.morph(b"brow", 9, 1),
    )

    face_model.bones.clear()
    simple = MorphController.from_pmx(face_model, rig=rig)
    simple.set_expression("brow", frame=1).set_mouth_open(0.25, frame=2)
    assert simple.plan().publishable
    simple.look_at((1, 0, -4), frame=3)
    assert not simple.plan().publishable
    with pytest.raises(ExpressionError, match="骨骼.*缺少"):
        simple.plan().require_edit_plan()


def test_custom_eye_basis_and_position_flags(face_model: PmxModel) -> None:
    """校验非单位眼部坐标基准与独立平移校准。"""
    bound = "left-named"
    face_model.bones[3].bone_flags.translateable = True
    angle = pi / 4
    basis = (0.0, sin(angle), 0.0, cos(angle))
    binding = EyeBoneBinding(
        bound,
        "right",
        forward=(1, 0, 0),
        center=(0, 0, 0),
        basis_xyzw=basis,
        allow_translation=True,
    )
    rig = MorphRigProfile(eye_bones=(binding,), gaze_bones=(bound,))
    controller = MorphController.from_pmx(face_model, rig=rig)
    controller.look_at((1, 0, -4), frame=3)
    controller.eyes.set_offset(bound, (0.25, 0.5, -0.125), frame=3)
    frames = parse_vmd_document(
        controller.plan().require_edit_plan().to_bytes()
    ).read_bone_frames()
    (key,) = frames
    head_direction = VmdRotation.rotate(
        basis, VmdRotation.rotate(VmdRotation.unit(key.rotation_xyzw), binding.forward)
    )
    assert head_direction == pytest.approx((1 / sqrt(17), 0, -4 / sqrt(17)), abs=1e-6)
    assert key.position == (0.25, 0.5, -0.125)


def test_conflict_policy_and_model_preconditions(
    tmp_path: Path, face_model: PmxModel, rig: MorphRigProfile
) -> None:
    """验证业务冲突和发布时仍持有原模型快照。"""
    path = tmp_path / "face.pmx"
    save_pmx(face_model, path)
    controller = MorphController.from_pmx(path, rig=rig)
    controller.set_expression("brow", frame=9, strength=0.5)
    controller.expressions.set_morph_key("brow", 0.25, frame=9)
    assert not controller.plan().publishable
    policy = MorphControlPolicy(expression=ExpressionFallbackPolicy(on_conflict="add"))
    plan = controller.plan(policy=policy).require_edit_plan()
    assert parse_vmd_document(plan.to_bytes()).read_morph_frames()[0].weight == 0.75
    target = tmp_path / "motion.vmd"
    path.write_bytes(b"changed")
    assert not controller.plan(policy=policy).publishable
    with pytest.raises(VmdSourceChangedError, match="内容已改变"):
        apply_vmd_edit(plan, target)
    assert not target.exists()
