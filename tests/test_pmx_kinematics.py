"""验证合成 PMX 骨架快照、FK 和 VMD 采样边界。"""

from math import atan2, cos, pi, sin, sqrt

import pytest

from pypmxvmd import (
    PmxKinematicsError,
    PmxMorphDependencies,
    PmxPoseEvaluator,
    PmxPoseInput,
    PmxPoseOptions,
    PmxSkeleton,
    PmxTransform,
    VmdPoseBinding,
    VmdPoseBindingOptions,
)
from pypmxvmd.common.models.pmx import (
    BoneFlags,
    PmxBone,
    PmxBoneIkLink,
    PmxModel,
    PmxMorph,
    PmxMorphItemBone,
    PmxMorphItemFlip,
    PmxMorphItemGroup,
    PmxRigidBody,
)
from pypmxvmd.common.models.vmd import VmdMorphFrame
from pypmxvmd.common.pmx.types import MorphType
from pypmxvmd.common.vmd.vmd_document import VmdDocument
from pypmxvmd.common.vmd.vmd_frame_codec import (
    VmdBoneKey,
    VmdIkKey,
    VmdIkToggle,
)
from pypmxvmd.common.vmd.vmd_rotation import VmdRotation
from pypmxvmd.common.vmd.vmd_sampler import VmdSampler


def _model(*bones: PmxBone) -> PmxModel:
    model = PmxModel()
    model.bones = list(bones)
    return model


def test_fk_composes_noncommuting_rotations_and_translated_parent() -> None:
    model = _model(
        PmxBone("支点", position=[1.0, 2.0, 0.0]),
        PmxBone("任意子骨", position=[2.0, 2.0, 0.0], parent_index=0),
        PmxBone("末端", position=[2.0, 3.0, 0.0], parent_index=1),
    )
    skeleton = PmxSkeleton.compile(model)
    evaluator = PmxPoseEvaluator(skeleton)
    root_rotation = (0.0, 0.0, sqrt(0.5), sqrt(0.5))
    child_rotation = (sqrt(0.5), 0.0, 0.0, sqrt(0.5))
    pose = PmxPoseInput(
        bone_deltas={
            0: PmxTransform((3.0, 0.0, 0.0), root_rotation),
            1: PmxTransform((0.0, 2.0, 0.0), child_rotation),
        }
    )

    result = evaluator.evaluate(pose)

    root, child, tip = (result.bone(i).model_transform for i in range(3))
    assert root is not None
    assert child is not None
    assert tip is not None
    assert root.translation == pytest.approx((4.0, 2.0, 0.0))
    assert child.translation == pytest.approx((2.0, 3.0, 0.0))
    assert child.rotation == pytest.approx((0.5, 0.5, 0.5, 0.5))
    assert tip.translation == pytest.approx((2.0, 3.0, 1.0))


def test_fk_supports_multiple_roots_scene_transform_and_index_closure() -> None:
    skeleton = PmxSkeleton.compile(
        _model(
            PmxBone("root-a", position=[1.0, 0.0, 0.0]),
            PmxBone("child", position=[2.0, 0.0, 0.0], parent_index=0),
            PmxBone("root-b", position=[0.0, 5.0, 0.0]),
        )
    )
    evaluator = PmxPoseEvaluator(skeleton)
    all_bones = evaluator.evaluate(PmxPoseInput())
    only_child = evaluator.evaluate(
        PmxPoseInput(),
        bone_indices=(1,),
        options=PmxPoseOptions(
            scene_root=PmxTransform((10.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0))
        ),
    )

    model_pose = all_bones.bone(1).model_transform
    assert model_pose is not None
    assert model_pose.translation == (2.0, 0.0, 0.0)
    assert tuple(only_child.bones) == (1,)
    assert only_child.dependencies.required == (0, 1)
    assert only_child.bone(1).model_transform == all_bones.bone(1).model_transform
    scene_pose = only_child.bone(1).scene_transform
    assert scene_pose is not None
    assert scene_pose.translation == (12.0, 0.0, 0.0)
    assert evaluator.evaluate(PmxPoseInput(), bone_indices=()).bones == {}


def test_compiled_skeleton_is_a_snapshot_and_random_access_is_repeatable() -> None:
    model = _model(
        PmxBone("root", position=[0.0, 0.0, 0.0]),
        PmxBone("child", position=[0.0, 1.0, 0.0], parent_index=0),
    )
    skeleton = PmxSkeleton.compile(model)
    model.bones[0].position[0] = 20.0
    evaluator = PmxPoseEvaluator(skeleton)
    pose = PmxPoseInput(bone_deltas={0: PmxTransform(rotation=(0.0, 0.0, 0.0, 2.0))})

    first = evaluator.evaluate(pose)
    evaluator.evaluate(PmxPoseInput(bone_deltas={0: PmxTransform((8.0, 0.0, 0.0))}))
    second = evaluator.evaluate(pose)

    assert skeleton.bones[0].position == (0.0, 0.0, 0.0)
    assert first == second
    child = first.bone(1).model_transform
    assert child is not None
    assert child.translation == pytest.approx((0.0, 1.0, 0.0))


@pytest.mark.parametrize(
    ("bones", "message"),
    [
        ((PmxBone("bad", parent_index=3),), "parent_index"),
        (
            (
                PmxBone("a", parent_index=1),
                PmxBone("b", parent_index=0),
            ),
            "循环",
        ),
    ],
)
def test_compile_rejects_invalid_parent_indices_and_cycles(
    bones: tuple[PmxBone, ...], message: str
) -> None:
    with pytest.raises(PmxKinematicsError, match=message):
        PmxSkeleton.compile(_model(*bones))


def test_evaluator_rejects_wrong_snapshot_and_unrequested_bone_lookup() -> None:
    skeleton = PmxSkeleton.compile(_model(PmxBone("root")))
    evaluator = PmxPoseEvaluator(skeleton)

    with pytest.raises(PmxKinematicsError, match="不同的 PMX 骨架"):
        evaluator.evaluate(PmxPoseInput(skeleton_fingerprint="different"))
    with pytest.raises(KeyError, match="不在本次姿态结果"):
        evaluator.evaluate(PmxPoseInput(), bone_indices=()).bone(0)


def test_vmd_sampler_locks_first_ik_key_and_chain_toggle_semantics() -> None:
    data = (
        VmdDocument.empty("model")
        .edit()
        .replace_ik_frames(
            (
                VmdIkKey(10, 0, (VmdIkToggle("chain-a", 0),)),
                VmdIkKey(
                    20,
                    1,
                    (VmdIkToggle("chain-a", 1), VmdIkToggle("chain-b", 0)),
                ),
            )
        )
        .plan()
        .to_bytes()
    )
    document = VmdDocument.from_bytes(data)
    sampler = VmdSampler(document)

    before = sampler.sample(5.5, output_frame=0).ik
    at_first = sampler.sample(10, output_frame=1).ik
    between = sampler.sample(15.5, output_frame=2).ik
    after = sampler.sample(20, output_frame=3).ik

    assert before == VmdIkKey(0, 0, ())
    assert at_first == VmdIkKey(1, 0, (VmdIkToggle("chain-a", 0),))
    assert between == VmdIkKey(2, 0, (VmdIkToggle("chain-a", 0),))
    assert after == VmdIkKey(
        3, 1, (VmdIkToggle("chain-a", 1), VmdIkToggle("chain-b", 0))
    )


def test_rotation_slerp_treats_opposite_quaternion_hemispheres_equally() -> None:
    rotation = (0.0, sqrt(0.5), 0.0, sqrt(0.5))
    opposite = (0.0, -rotation[1], 0.0, -rotation[3])

    halfway = VmdRotation.slerp(rotation, opposite, 0.5)

    assert abs(
        sum(left * right for left, right in zip(rotation, halfway, strict=True))
    ) == pytest.approx(1.0)


def test_vmd_binding_connects_bone_morph_and_ik_tracks_to_pose_input() -> None:
    model = _model(
        PmxBone("根", position=[0.0, 0.0, 0.0]),
        PmxBone("指先", position=[0.0, 1.0, 0.0], parent_index=0),
        PmxBone(
            "足IK",
            bone_flags=BoneFlags(ik=True),
            ik_target_index=1,
            ik_loop_count=4,
            ik_angle_limit=0.5,
        ),
    )
    model.morphs = [
        PmxMorph(
            "笑顔",
            morph_type=MorphType.BONE,
            items=[PmxMorphItemBone(1, [0.0, 0.25, 0.0])],
        )
    ]
    data = (
        VmdDocument.empty("model")
        .edit()
        .replace_bone_frames((VmdBoneKey("根", 0, (1.0, 0.0, 0.0)),))
        .replace_morph_frames((VmdMorphFrame("笑顔", 0, 0.75),))
        .replace_ik_frames((VmdIkKey(0, 0, (VmdIkToggle("足IK", 0),)),))
        .plan()
        .to_bytes()
    )
    document = VmdDocument.from_bytes(data)
    skeleton = PmxSkeleton.compile(model)

    binding = VmdPoseBinding.bind(skeleton, document)
    pose = binding.sample(0)

    assert binding.report.bone_tracks == {"根": 0}
    assert binding.report.morph_tracks == {"笑顔": 0}
    assert binding.report.ik_tracks == {"足IK": 2}
    assert pose.skeleton_fingerprint == skeleton.fingerprint
    assert pose.source_sha256 == document.source_sha256
    assert pose.bone_deltas[0].translation == (1.0, 0.0, 0.0)
    assert pose.morph_weights == {0: 0.75}
    assert pose.ik_enabled == {2: False}
    assert pose.display_enabled is False


def test_vmd_binding_reports_ambiguous_names_and_allows_explicit_mapping() -> None:
    skeleton = PmxSkeleton.compile(
        _model(PmxBone("同名"), PmxBone("同名", position=[0.0, 2.0, 0.0]))
    )
    data = (
        VmdDocument.empty("model")
        .edit()
        .replace_bone_frames((VmdBoneKey("同名", 0),))
        .plan()
        .to_bytes()
    )
    document = VmdDocument.from_bytes(data)

    unresolved = VmdPoseBinding.bind(skeleton, document)
    resolved = VmdPoseBinding.bind(
        skeleton,
        document,
        options=VmdPoseBindingOptions(bone_tracks={"同名": 1}),
    )

    assert unresolved.report.bone_tracks == {}
    assert unresolved.report.unbound_bones == ("同名",)
    assert any(item.code == "ambiguous_name" for item in unresolved.report.diagnostics)
    assert resolved.report.bone_tracks == {"同名": 1}
    assert resolved.sample(0).bone_deltas.keys() == {1}


def _ik_model(
    goal: list[float],
    links: list[PmxBoneIkLink],
    *,
    steps: int = 40,
    angle: float = 0.25,
) -> PmxModel:
    return _model(
        PmxBone("关节"),
        PmxBone("末端", position=[1.0, 0.0, 0.0], parent_index=0),
        PmxBone(
            "控制",
            position=goal,
            bone_flags=BoneFlags(ik=True),
            ik_target_index=1,
            ik_loop_count=steps,
            ik_angle_limit=angle,
            ik_links=links,
        ),
        PmxBone(
            "付与",
            bone_flags=BoneFlags(inherit_rot=True),
            inherit_parent_index=0,
            inherit_ratio=1.0,
        ),
        PmxBone("独立", position=[4.0, 5.0, 6.0]),
    )


@pytest.mark.parametrize(
    ("goal", "expected", "residual"),
    [
        ([0, 1, 0], (0, 1, 0), 0),
        ([-1, 0, 0], (-1, 0, 0), 0),
        ([0, 3, 0], (0, 1, 0), 2),
        ([0, 0, 0], (1, 0, 0), 1),
    ],
)
def test_ccd_convergence_unreachable_and_degenerate_goal(
    goal: list[float],
    expected: tuple[float, float, float],
    residual: float,
) -> None:
    evaluator = PmxPoseEvaluator(
        PmxSkeleton.compile(_ik_model(goal, [PmxBoneIkLink(0)]))
    )
    pose = PmxPoseInput(ik_enabled={2: True})
    partial = evaluator.evaluate(pose, bone_indices=(1, 3))
    all_bones = evaluator.evaluate(pose)
    tip = partial.bone(1).model_transform
    assert tip is not None
    assert tip.translation == pytest.approx(expected, abs=1e-7)
    receipt = partial.ik_results[0]
    assert receipt.final_residual == pytest.approx(residual, abs=1e-7)
    assert receipt.converged is (residual == 0)
    assert receipt.affected_bones == (0, 1, 3)
    assert partial.bone(1) == all_bones.bone(1)
    assert partial.bone(3) == all_bones.bone(3)
    assert all_bones.bone(3).local_transform == all_bones.bone(0).local_transform
    disabled = evaluator.evaluate(PmxPoseInput())
    assert disabled.ik_results[0].stop_reason == "disabled"
    disabled_tip = disabled.bone(1).model_transform
    assert disabled_tip is not None
    assert disabled_tip.translation == (1, 0, 0)
    assert evaluator.evaluate(pose) == all_bones


def test_ccd_respects_step_and_locked_nonzero_hinge_axis() -> None:
    locked = pi / 3
    link = PmxBoneIkLink(0, [locked, 0, 0], [locked, 0, pi / 3])
    skeleton = PmxSkeleton.compile(_ik_model([0, 1, 0], [link], steps=1, angle=0.2))
    evaluator = PmxPoseEvaluator(skeleton)
    result = evaluator.evaluate(PmxPoseInput(ik_enabled={2: True}))
    root = result.bone(0).model_transform
    tip = result.bone(1).model_transform
    assert root is not None
    assert tip is not None
    assert tip.translation == pytest.approx((cos(0.2), sin(0.2), 0))
    assert VmdRotation.rotate(root.rotation, (0, 1, 0))[2] == pytest.approx(sin(locked))
    assert result.ik_results[0].iterations == 1
    assert result.ik_results[0].stop_reason == "iteration_limit"


def test_ccd_with_two_active_axes_retains_a_locked_axis() -> None:
    x, y, z = 0.3, -0.25, 0.45
    # Rz(z) Ry(y) Rx(x) 作用于 (0, 1, 0)。
    goal = [
        cos(z) * sin(y) * sin(x) - sin(z) * cos(x),
        sin(z) * sin(y) * sin(x) + cos(z) * cos(x),
        cos(y) * sin(x),
    ]
    model = _ik_model(
        goal,
        [PmxBoneIkLink(0, [-0.8, -0.8, z], [0.8, 0.8, z])],
        steps=100,
        angle=0.25,
    )
    model.bones[1].position = [0.0, 1.0, 0.0]
    result = PmxPoseEvaluator(PmxSkeleton.compile(model)).evaluate(
        PmxPoseInput(ik_enabled={2: True})
    )
    tip = result.bone(1).model_transform
    joint = result.bone(0).local_transform
    assert tip is not None
    assert joint is not None
    a, b, c, d = joint.rotation
    z_actual = atan2(2 * (d * c + a * b), 1 - 2 * (b * b + c * c))
    assert z_actual == pytest.approx(z, abs=1e-8)
    assert tip.translation == pytest.approx(goal, abs=1e-5)


def test_ccd_overlapping_chains_follow_deformation_layers() -> None:
    model = _ik_model([0, 1, 0], [PmxBoneIkLink(0)])
    model.bones[2].deform_layer = 2
    model.bones.append(
        PmxBone(
            "较早控制",
            position=[0, -1, 0],
            bone_flags=BoneFlags(ik=True),
            ik_target_index=1,
            ik_loop_count=30,
            ik_angle_limit=0.35,
            ik_links=[PmxBoneIkLink(0)],
        )
    )
    evaluator = PmxPoseEvaluator(PmxSkeleton.compile(model))
    result = evaluator.evaluate(
        PmxPoseInput(ik_enabled={2: True, 5: True}), bone_indices=(1,)
    )
    tip = result.bone(1).model_transform
    assert tip is not None
    assert tip.translation == pytest.approx((0, 1, 0), abs=1e-7)
    assert [item.controller_index for item in result.ik_results] == [5, 2]
    assert all(item.converged for item in result.ik_results)


def test_ccd_can_fold_an_initially_straight_two_link_chain() -> None:
    model = _model(
        PmxBone("支点"),
        PmxBone("铰链", parent_index=0, position=[1, 0, 0]),
        PmxBone("末端", parent_index=1, position=[2, 0, 0]),
        PmxBone(
            "控制",
            position=[1.5, 0, 0],
            bone_flags=BoneFlags(ik=True),
            ik_target_index=2,
            ik_loop_count=150,
            ik_angle_limit=0.3,
            ik_links=[PmxBoneIkLink(1, [0, 0, -pi], [0, 0, 0]), PmxBoneIkLink(0)],
        ),
    )
    evaluator = PmxPoseEvaluator(PmxSkeleton.compile(model))
    result = evaluator.evaluate(PmxPoseInput(ik_enabled={3: True}), bone_indices=(1, 2))
    joint = result.bone(1).model_transform
    tip = result.bone(2).model_transform
    assert joint is not None
    assert tip is not None
    assert joint.translation == pytest.approx((0.75, sqrt(1 - 0.75**2), 0), abs=1e-6)
    assert tip.translation == pytest.approx((1.5, 0, 0), abs=1e-6)
    assert result.ik_results[0].converged


def test_local_axis_basis_and_fixed_axis_twist_are_independent() -> None:
    model = _model(
        PmxBone(
            "捩骨",
            bone_flags=BoneFlags(has_fixedaxis=True, has_localaxis=True),
            fixed_axis=[2, 0, 0],
            local_axis_x=[0, 2, 0],
            local_axis_z=[0, 1, 2],
        ),
        PmxBone("骨端", parent_index=0, position=[0, 1, 0]),
    )
    skeleton = PmxSkeleton.compile(model)
    assert skeleton.bone(0).local_basis() == ((0, 1, 0), (-1, 0, 0), (0, 0, 1))
    qx = (sin(pi / 8), 0.0, 0.0, cos(pi / 8))
    qz = (0.0, 0.0, sin(pi / 6), cos(pi / 6))
    pose = PmxPoseInput(
        bone_deltas={0: PmxTransform(rotation=VmdRotation.multiply(qz, qx))}
    )
    result = PmxPoseEvaluator(skeleton).evaluate(pose, bone_indices=(1,))
    tip = result.bone(1).model_transform
    assert tip is not None
    assert tip.translation == pytest.approx((0, sqrt(0.5), sqrt(0.5)))


def test_morph_dependency_reports_weighted_paths_flip_and_cycles() -> None:
    model = _model(PmxBone("受影响"), PmxBone("独立"))
    model.morphs = [
        PmxMorph(
            "单骨",
            morph_type=MorphType.BONE,
            items=[PmxMorphItemBone(0, [1, 0, 0])],
        ),
        PmxMorph("组", morph_type=MorphType.GROUP, items=[PmxMorphItemGroup(0, 0.25)]),
        PmxMorph("翻转", morph_type=MorphType.FLIP, items=[PmxMorphItemFlip(1, 0.5)]),
        PmxMorph(
            "循环",
            morph_type=MorphType.GROUP,
            items=[
                PmxMorphItemGroup(3, 0.2),
                PmxMorphItemGroup(0, 0.5),
            ],
        ),
    ]
    skeleton = PmxSkeleton.compile(model)
    report = PmxMorphDependencies(skeleton).query((0, 1, 2, 3))
    assert report.affected_bones == (0,)
    assert report.overlaps == (0, 1)
    paths = {path.indices: (path.weight, path.issue) for path in report.paths}
    assert paths[(1, 0)] == (0.25, None)
    assert paths[(2, 1, 0)] == (None, "flip_morph")
    assert paths[(3, 3)] == (None, "morph_cycle")
    evaluator = PmxPoseEvaluator(skeleton)
    for index, code in ((2, "flip_morph"), (3, "morph_cycle")):
        result = evaluator.evaluate(PmxPoseInput(morph_weights={index: 1}))
        assert result.bone(0).model_transform is None
        assert result.bone(0).diagnostics[0].code == code
        assert result.bone(1).status == "available"


def test_fk_combines_group_morph_and_append_in_source_index_order() -> None:
    qz = sqrt(0.5)
    model = _model(
        PmxBone("根"),
        PmxBone("局部", position=[1, 0, 0], parent_index=0),
        PmxBone(
            "普通付与",
            bone_flags=BoneFlags(inherit_trans=True, inherit_rot=True),
            inherit_parent_index=1,
            inherit_ratio=1.0,
        ),
        PmxBone(
            "局部付与",
            bone_flags=BoneFlags(
                inherit_trans=True, inherit_rot=True, inherit_local=True
            ),
            inherit_parent_index=1,
            inherit_ratio=-2.0,
        ),
    )
    model.morphs = [
        PmxMorph(
            "旋转X",
            morph_type=MorphType.BONE,
            items=[PmxMorphItemBone(1, [0, 0, 2], [qz, 0, 0, qz])],
        ),
        PmxMorph(
            "旋转Y",
            morph_type=MorphType.BONE,
            items=[PmxMorphItemBone(1, [0, 1, 0], [0, qz, 0, qz])],
        ),
        PmxMorph(
            "组",
            morph_type=MorphType.GROUP,
            items=[PmxMorphItemGroup(1, 1), PmxMorphItemGroup(0, 0.5)],
        ),
    ]
    skeleton = PmxSkeleton.compile(model)
    result = PmxPoseEvaluator(skeleton).evaluate(
        PmxPoseInput(
            bone_deltas={0: PmxTransform(rotation=(0, 0, qz, qz))},
            morph_weights={2: 1},
        )
    )
    child = result.bone(1).local_transform
    global_append = result.bone(2).local_transform
    local_append = result.bone(3).local_transform
    assert child is not None
    assert global_append is not None
    assert local_append is not None
    assert child.rotation == pytest.approx(
        (sin(pi / 8) * qz, cos(pi / 8) * qz, sin(pi / 8) * qz, cos(pi / 8) * qz)
    )
    assert child.translation == (1, 1, 1)
    assert global_append.translation == (0, 1, 1)
    assert local_append.translation == pytest.approx((4, -2, -2))


def test_external_and_physics_inputs_propagate_only_to_dependents() -> None:
    model = _model(
        PmxBone(
            "外部",
            bone_flags=BoneFlags(has_external_parent=True),
            external_parent_index=12345,
        ),
        PmxBone("物理", parent_index=0, position=[0, 1, 0]),
        PmxBone(
            "后置",
            parent_index=1,
            position=[0, 2, 0],
            bone_flags=BoneFlags(deform_after_phys=True),
        ),
        PmxBone("独立"),
    )
    model.rigidbodies = [PmxRigidBody(bone_index=1)]
    evaluator = PmxPoseEvaluator(PmxSkeleton.compile(model))
    missing = evaluator.evaluate(PmxPoseInput())
    assert missing.bone(2).status == "unavailable"
    assert (0, 1, 2) in {issue.bone_path for issue in missing.bone(2).diagnostics}
    assert missing.bone(3).status == "available"
    external = {12345: PmxTransform((5, 0, 0))}
    physics_missing = evaluator.evaluate(
        PmxPoseInput(),
        options=PmxPoseOptions(
            phase="after_physics",
            external_parents=external,
        ),
    )
    assert [issue.code for issue in physics_missing.bone(2).diagnostics] == [
        "physics_transform_required"
    ]
    supplied = evaluator.evaluate(
        PmxPoseInput(),
        options=PmxPoseOptions(
            phase="after_physics",
            external_parents=external,
            physics_transforms={1: PmxTransform((6, 2, 0))},
        ),
    )
    tip = supplied.bone(2).model_transform
    assert tip is not None
    assert tip.translation == (6, 3, 0)


def test_skeleton_dependency_and_descendant_caches_enforce_bounds_and_validation() -> (
    None
):
    """验证依赖缓存具备容量上限且不会绕过布尔或越界校验。"""
    model = _model(
        *(PmxBone(f"b{i}", parent_index=i - 1 if i > 0 else -1) for i in range(140))
    )
    skeleton = PmxSkeleton.compile(model)
    first = skeleton.dependencies([1])
    second = skeleton.dependencies([1])
    assert first is second
    with pytest.raises(PmxKinematicsError):
        skeleton.dependencies([True])  # type: ignore[list-item]
    with pytest.raises(PmxKinematicsError):
        skeleton.dependencies([-1])

    desc_first = skeleton.descendants(0)
    desc_second = skeleton.descendants(0)
    assert desc_first is desc_second

    for index in range(140):
        skeleton.dependencies([index])
    assert len(skeleton._dep_cache) <= 128


def test_ik_pruning_preserves_branch_grant_fixed_axis_and_scene_root() -> None:
    """验证 IK 局部子图剪枝与延后刷新不改变旁支、付与、固定轴与场景变换。"""
    model = _model(
        PmxBone("根"),
        PmxBone("中段", parent_index=0, position=[1, 0, 0]),
        PmxBone(
            "中间固定轴",
            parent_index=1,
            position=[1.5, 0, 0],
            fixed_axis=[0, 0, 1],
        ),
        PmxBone("末端", parent_index=2, position=[2, 0, 0]),
        PmxBone(
            "控制",
            position=[1.4, 0.8, 0],
            bone_flags=BoneFlags(ik=True),
            ik_target_index=3,
            ik_loop_count=60,
            ik_angle_limit=0.3,
            ik_links=[PmxBoneIkLink(1), PmxBoneIkLink(0)],
        ),
        PmxBone("旁支饰品", parent_index=0, position=[0, 1, 0]),
        PmxBone("旁支末梢", parent_index=5, position=[0, 2, 0]),
        PmxBone(
            "旁支付与",
            parent_index=0,
            position=[0, -1, 0],
            bone_flags=BoneFlags(inherit_rot=True),
            inherit_parent_index=1,
            inherit_ratio=0.5,
        ),
    )
    skeleton = PmxSkeleton.compile(model)
    evaluator = PmxPoseEvaluator(skeleton)
    pose = PmxPoseInput(ik_enabled={4: True})
    scene_root = PmxTransform((10.0, 20.0, 30.0), (0.0, 0.0, 0.0, 1.0))
    options = PmxPoseOptions(scene_root=scene_root)

    full = evaluator.evaluate(pose, options=options)
    partial = evaluator.evaluate(pose, bone_indices=(3, 6, 7), options=options)

    assert full.ik_results[0].converged
    for idx in (3, 6, 7):
        assert partial.bone(idx) == full.bone(idx)
    # 旁支与场景变换均应正确刷新
    for idx in range(len(model.bones)):
        bone_pose = full.bone(idx)
        assert bone_pose.model_transform is not None
        assert bone_pose.scene_transform is not None
        assert bone_pose.scene_transform.translation == pytest.approx(
            (
                bone_pose.model_transform.translation[0] + 10.0,
                bone_pose.model_transform.translation[1] + 20.0,
                bone_pose.model_transform.translation[2] + 30.0,
            ),
            abs=1e-12,
        )
    # 旁支饰品应随根骨旋转而偏离初始 (0, 1, 0)
    branch_tip = full.bone(6).model_transform
    assert branch_tip is not None
    assert branch_tip.translation != pytest.approx((0.0, 2.0, 0.0), abs=1e-3)
    # 旁支付与应继承中段一半旋转
    grant_pose = full.bone(7).local_transform
    assert grant_pose is not None
    assert grant_pose.rotation != (0.0, 0.0, 0.0, 1.0)
