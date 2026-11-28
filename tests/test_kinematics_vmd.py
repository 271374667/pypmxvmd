"""核对 VMD 绑定、相机空间与局部编辑的联合契约。"""

from hashlib import sha256
from math import cos, pi, sin
from pathlib import Path

import pytest

from pypmxvmd import (
    EyeBoneBinding,
    MorphController,
    MorphControlPolicy,
    MorphRigProfile,
    PmxEyeAim,
    PmxKinematicsError,
    PmxPoseEvaluator,
    PmxPoseInput,
    PmxSkeleton,
    PmxTransform,
    VmdBoneKey,
    VmdBoneTransform,
    VmdCameraKey,
    VmdCameraSampler,
    VmdDocument,
    VmdIkKey,
    VmdIkToggle,
    VmdPoseBinding,
    VmdPoseBindingOptions,
    VmdReadOptions,
    VmdSection,
    VmdSourceChangedError,
    apply_vmd_edit,
)
from pypmxvmd.common.models.pmx import (
    BoneFlags,
    PmxBone,
    PmxBoneIkLink,
    PmxModel,
    PmxMorph,
)
from pypmxvmd.common.models.vmd import VmdMorphFrame
from pypmxvmd.common.vmd.vmd_frame_codec import VmdFrameCodec
from pypmxvmd.common.vmd.vmd_rotation import VmdRotation


def _five_bone_skeleton() -> PmxSkeleton:
    model = PmxModel()
    model.bones = [
        PmxBone("根", position=[0, 0, 3]),
        PmxBone("任意継手", position=[0, 2, 3], parent_index=0, deform_layer=1),
        PmxBone("第一关节", position=[0, 5, 0]),
        PmxBone("端点", position=[1, 5, 0], parent_index=2),
        PmxBone(
            "控制",
            position=[0, 6, 0],
            bone_flags=BoneFlags(ik=True),
            ik_target_index=3,
            ik_loop_count=30,
            ik_angle_limit=0.4,
            ik_links=[PmxBoneIkLink(2)],
        ),
    ]
    return PmxSkeleton.compile(model)


def test_five_bone_reference_trajectory_and_four_independent_curves() -> None:
    base = VmdBoneKey("根", 0)
    block = bytearray(base.interpolation)
    block[2:4] = bytes((11, 23))
    for index, start in enumerate((0, 1, 17, 18)):
        block[start] = 0
        block[4 + index] = (0, 127, 0, 127)[index]
        block[8 + index] = 127
        block[12 + index] = (0, 127, 127, 0)[index]
    # R 的 X 控制点与其余三路不同以得到第四个中点值。
    block[18], block[11] = 127, 127
    # R 的控制点为 (1,1),(1,0)。x=.5 对应参数 u=1-cbrt(.5)。
    u = 1 - (0.5 ** (1 / 3))
    rotation_weight = 3 * (1 - u) ** 2 * u + u**3
    end = VmdBoneKey("根", 10, (10, 20, 30), (0, 0, 1, 0), bytes(block))
    document = VmdDocument.from_bytes(
        VmdDocument.empty("5 bones")
        .edit()
        .replace_bone_frames((base, end))
        .replace_ik_frames(
            (
                VmdIkKey(5, 0, (VmdIkToggle("控制", 0),)),
                VmdIkKey(8, 1, (VmdIkToggle("控制", 1),)),
            )
        )
        .plan()
        .to_bytes()
    )
    skeleton = _five_bone_skeleton()
    evaluator = PmxPoseEvaluator(skeleton)
    right = VmdPoseBinding.bind(skeleton, document)
    left = VmdPoseBinding.bind(
        skeleton,
        document,
        options=VmdPoseBindingOptions(bone_curve="left", ik_before_first="first_key"),
    )
    assert document.read_bone_frames()[1].interpolation == bytes(block)
    pose = right.sample(5)
    assert pose.bone_deltas[0].translation == pytest.approx((1.25, 17.5, 15))
    assert pose.bone_deltas[0].rotation == pytest.approx(
        (0, 0, sin(pi * rotation_weight / 2), cos(pi * rotation_weight / 2)), abs=1e-7
    )
    assert right.sample(0).ik_sources == {4: "vmd_before_first"}
    assert right.sample(0).ik_enabled == {4: True}
    assert left.sample(0).ik_sources == {4: "vmd_first_key"}
    assert left.sample(0).display_enabled is False
    assert left.sample(5).bone_deltas[0].translation == pytest.approx((5, 10, 15))
    assert right.sample(10).bone_deltas[0] == right.sample(50).bone_deltas[0]
    for frame, expected in (
        (8, (0, 6, 0)),
        (0, (1, 5, 0)),
        (7.5, (1, 5, 0)),
        (5, (1, 5, 0)),
    ):
        result = evaluator.evaluate(left.sample(frame), bone_indices=(3,))
        tip = result.bone(3).model_transform
        assert tip is not None
        assert tip.translation == pytest.approx(expected, abs=1e-6)
    manual = PmxPoseInput(
        bone_deltas={0: PmxTransform((5, 10, 15), (0, 0, 2**-0.5, 2**-0.5))}
    )
    assert evaluator.evaluate(left.sample(5)).bone(1) == evaluator.evaluate(
        manual
    ).bone(1)


def test_camera_cut_orthographic_projection_and_scene_time_mapping() -> None:
    interpolation = bytes((20, 107, 20, 107)) * 6
    document = VmdDocument.from_bytes(
        VmdDocument.empty()
        .edit()
        .replace_camera_frames(
            (
                VmdCameraKey(0, -2, (0, 0, 0), (0, pi / 2, 0), interpolation, 50, 0),
                VmdCameraKey(1, 3, (0, 2, 0), (0, 0, 0), interpolation, 30, 1),
            )
        )
        .plan()
        .to_bytes()
    )
    sampler = VmdCameraSampler(document)
    first = sampler.sample(
        1, frame_map=lambda frame: frame / 2, scene_root=PmxTransform((0, 1, 2))
    )
    assert first is not None
    assert first.holding_cut
    assert first.perspective
    assert first.position == pytest.approx((2, 1, 2), abs=1e-7)
    assert first.forward == pytest.approx((-1, 0, 0), abs=1e-7)
    final = sampler.sample(1)
    assert final is not None
    assert final.perspective is False
    assert final.position == (0, 2, 3)
    assert final.forward == (0, 0, -1)
    assert final.fov_degrees == 30
    assert VmdCameraSampler(VmdDocument.empty()).sample(0) is None


def test_custom_bone_edit_keeps_other_bytes_and_revalidates_source(
    tmp_path: Path,
) -> None:
    data = (
        VmdDocument.empty()
        .edit()
        .replace_bone_frames(
            (
                VmdBoneKey("任意継手", 0),
                VmdBoneKey("保留骨", 1, (1, 2, 3)),
            )
        )
        .plan()
        .to_bytes()
        + b"opaque"
    )
    original = tmp_path / "source.vmd"
    original.write_bytes(data)
    options = VmdReadOptions(allow_opaque_tail=True)
    document = VmdDocument.from_file(original, options=options)
    plan = (
        document.edit()
        .set_bone_transforms(
            (
                VmdBoneTransform("任意継手", 0, position=(0, 3, 0)),
                VmdBoneTransform("任意継手", 5, position=(1, 3, 0)),
            )
        )
        .plan()
    )
    preview = VmdDocument.from_bytes(plan.to_bytes(), options=options)
    old_bone = document.read_section_bytes(VmdSection.BONE)
    new_bone = preview.read_section_bytes(VmdSection.BONE)
    assert old_bone is not None
    assert new_bone is not None
    assert new_bone[20:32] != old_bone[20:32]
    assert new_bone[32:226] == old_bone[32:226]
    for section in set(VmdSection) - {VmdSection.BONE}:
        assert preview.read_section_bytes(section) == document.read_section_bytes(
            section
        )
    assert preview.source_bytes[slice(*preview.tail_span)] == b"opaque"
    result = apply_vmd_edit(plan, tmp_path / "output.vmd")
    assert result.source_sha256 == sha256(data).hexdigest()
    assert original.read_bytes() == data
    original.write_bytes(data + b"changed")
    with pytest.raises(VmdSourceChangedError, match="来源内容已改变"):
        apply_vmd_edit(plan, tmp_path / "stale.vmd")


def test_duplicate_bone_track_blocks_only_affected_pose() -> None:
    document = VmdDocument.empty()
    duplicate = VmdFrameCodec.encode_bone(VmdBoneKey("根", 8, (1, 0, 0)))
    independent = VmdFrameCodec.encode_bone(VmdBoneKey("第一関節", 8, (0, 1, 0)))
    parsed = VmdDocument.from_bytes(
        document.source_bytes[:50]
        + (3).to_bytes(4, "little")
        + duplicate
        + duplicate
        + independent
        + document.source_bytes[54:]
    )
    model = PmxModel()
    model.bones = [
        PmxBone("根"),
        PmxBone("子骨", parent_index=0),
        PmxBone("第一関節"),
    ]
    skeleton = PmxSkeleton.compile(model)
    binding = VmdPoseBinding.bind(skeleton, parsed)
    assert binding.report.bone_tracks == {"第一関節": 2}
    assert binding.report.unbound_bones == ("根",)
    assert binding.report.diagnostics[0].code == "duplicate_frame"
    result = PmxPoseEvaluator(skeleton).evaluate(binding.sample(8))
    assert result.bone(1).model_transform is None
    assert result.bone(1).diagnostics[0].bone_path == (0, 1)
    good = result.bone(2).model_transform
    assert good is not None
    assert good.translation == (0, 1, 0)


def test_cp932_alias_bytes_are_reported_and_block_binding() -> None:
    empty = VmdDocument.empty().source_bytes
    name = "\u222a"
    first = VmdFrameCodec.encode_bone(VmdBoneKey(name, 0))
    second = VmdFrameCodec.encode_bone(VmdBoneKey(name, 1))
    original = bytes.fromhex("81be").ljust(15, b"\0")
    alias = bytes.fromhex("879c").ljust(15, b"\0")
    doc = VmdDocument.from_bytes(
        empty[:50]
        + (2).to_bytes(4, "little")
        + original
        + first[15:]
        + alias
        + second[15:]
        + empty[54:]
    )
    model = PmxModel()
    model.bones = [PmxBone(name)]
    skeleton = PmxSkeleton.compile(model)
    binding = VmdPoseBinding.bind(skeleton, doc)
    (track,) = binding.report.tracks
    assert track.raw_name_fields == (original, alias)
    assert track.candidate_indices == (0,)
    assert track.target_index is None
    assert track.reason == "name_encoding_conflict"
    assert (
        PmxPoseEvaluator(skeleton).evaluate(binding.sample(0)).bone(0).status
        == "unavailable"
    )


def test_repeat_ik_frame_leaves_unrelated_chain_available() -> None:
    model = PmxModel()
    for suffix in ("a", "b"):
        offset = len(model.bones)
        model.bones.extend(
            (
                PmxBone(f"link_{suffix}"),
                PmxBone(f"tip_{suffix}", parent_index=offset, position=[1, 0, 0]),
                PmxBone(
                    f"ik_{suffix}",
                    bone_flags=BoneFlags(ik=True),
                    position=[0, 1, 0],
                    ik_target_index=offset + 1,
                    ik_loop_count=10,
                    ik_angle_limit=0.5,
                    ik_links=[PmxBoneIkLink(offset)],
                ),
            )
        )
    empty = VmdDocument.empty()
    keys = (
        VmdIkKey(3, 1, (VmdIkToggle("ik_a", 1), VmdIkToggle("ik_b", 1))),
        VmdIkKey(3, 0, (VmdIkToggle("ik_a", 0),)),
    )
    offset = empty.tail_span[0] - 4
    doc = VmdDocument.from_bytes(
        empty.source_bytes[:offset]
        + (2).to_bytes(4, "little")
        + b"".join(VmdFrameCodec.encode_ik(key) for key in keys)
    )
    skeleton = PmxSkeleton.compile(model)
    binding = VmdPoseBinding.bind(skeleton, doc)
    pose = binding.sample(3)
    assert binding.report.ik_tracks == {"ik_b": 5}
    assert pose.display_enabled is None
    assert {issue.code for issue in binding.report.diagnostics} == {
        "duplicate_display_frame",
        "duplicate_frame",
    }
    result = PmxPoseEvaluator(skeleton).evaluate(pose)
    assert result.bone(1).status == "unavailable"
    assert result.ik_results[1].converged
    tip = result.bone(4).model_transform
    assert tip is not None
    assert tip.translation == pytest.approx((0, 1, 0), abs=1e-7)


def test_same_frame_camera_aim_and_eye_edit_preserve_existing_tracks() -> None:
    model = PmxModel()
    model.bones = [
        PmxBone("頭", position=[0, 3, 0]),
        PmxBone("両目", parent_index=0, position=[0, 3, 0]),
        PmxBone(
            "左目",
            parent_index=0,
            position=[0.5, 3, 0],
            bone_flags=BoneFlags(inherit_rot=True),
            inherit_parent_index=1,
            inherit_ratio=1.0,
        ),
        PmxBone(
            "右目",
            parent_index=0,
            position=[-0.5, 3, 0],
            bone_flags=BoneFlags(inherit_rot=True),
            inherit_parent_index=1,
            inherit_ratio=1.0,
        ),
    ]
    model.morphs = [PmxMorph("あ")]
    source = VmdDocument.from_bytes(
        VmdDocument.empty()
        .edit()
        .replace_bone_frames(
            (
                VmdBoneKey("頭", 3, (1, 0, 0), (0, sin(0.1), 0, cos(0.1))),
                VmdBoneKey("両目", 3, rotation_xyzw=(sin(0.1), 0, 0, cos(0.1))),
                VmdBoneKey("右目", 3),
            )
        )
        .replace_morph_frames((VmdMorphFrame("あ", 3, 0.75),))
        .replace_camera_frames(
            (
                VmdCameraKey(
                    3,
                    -6,
                    (1.2, 3.5, 0),
                    (0, 0, 0),
                    bytes((20, 107, 20, 107)) * 6,
                    35,
                    0,
                ),
            )
        )
        .plan()
        .to_bytes()
    )
    skeleton = PmxSkeleton.compile(model)
    evaluator = PmxPoseEvaluator(skeleton)
    current = evaluator.evaluate(VmdPoseBinding.bind(skeleton, source).sample(3))
    camera = VmdCameraSampler(source).sample(3)
    assert camera is not None
    aimer = PmxEyeAim(skeleton)
    controller = MorphController.from_pmx(
        model,
        rig=MorphRigProfile(
            head_bone="頭",
            eye_bones=(EyeBoneBinding("左目", "left"), EyeBoneBinding("右目", "right")),
            gaze_bones=("左目", "右目"),
        ),
    )
    for index in (2, 3):
        request = aimer.calculate(current, index, camera.position)
        assert not request.limited
        controller.eyes.set_rotation(request.bone_name, request.rotation_xyzw, frame=3)
    plan = controller.plan(
        source,
        policy=MorphControlPolicy(
            protected_bone_tracks=frozenset({"右目"}),
            protected_morph_tracks=frozenset({"あ"}),
        ),
    ).require_edit_plan()
    output = VmdDocument.from_bytes(plan.to_bytes())
    assert source.read_bone_frames() == output.read_bone_frames()[:3]
    assert [key.bone_name for key in output.read_bone_frames()[3:]] == ["左目"]
    for section in set(VmdSection) - {VmdSection.BONE}:
        assert source.read_section_bytes(section) == output.read_section_bytes(section)
    final = evaluator.evaluate(VmdPoseBinding.bind(skeleton, output).sample(3))
    assert final.bone(0) == current.bone(0)
    assert final.bone(3) == current.bone(3)
    eye = final.bone(2).model_transform
    assert eye is not None
    x, y, z = camera.position
    a, b, c = eye.translation
    expected = VmdRotation.unit_vector((x - a, y - b, z - c))
    assert VmdRotation.rotate(eye.rotation, (0, 0, -1)) == pytest.approx(
        expected, abs=1e-6
    )
    assert aimer.calculate(current, 2, (3, 30, 20)).limited
    with pytest.raises(PmxKinematicsError, match="过于靠近"):
        aimer.calculate(current, 2, eye.translation)
