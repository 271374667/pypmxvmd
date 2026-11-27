"""逐字节验证 Bone、Camera、Light、Shadow 和 IK 编辑。"""

from struct import pack

import pytest

from pypmxvmd import (
    VmdBoneKey,
    VmdBoneTransform,
    VmdCameraKey,
    VmdDocument,
    VmdEditConflictError,
    VmdEncodingError,
    VmdIkKey,
    VmdIkToggle,
    VmdLightKey,
    VmdReadOptions,
    VmdSection,
    VmdShadowKey,
    parse_vmd_document,
)
from tests.fixtures.vmd_builder import VmdBuilder


def test_bone_transform_changes_only_selected_bytes() -> None:
    """核对已有骨骼位置、完整插值及物理标志原样保留。"""
    data = VmdBuilder.build(VmdBuilder.morph(b"keep", 8, 0.5))
    document = parse_vmd_document(data)
    (before,) = document.read_bone_frames()
    assert before.rotation_xyzw == (0.125, 0.25, 0.5, 0.75)
    assert before.physics_markers == bytes((2, 3))
    rotation = (0.0, 0.0, 0.0, 1.0)
    changed = (
        document.edit()
        .set_bone_transforms(
            [VmdBoneTransform("bone", 9, rotation_xyzw=rotation)], mode="update"
        )
        .plan()
    )
    start = 50 + 4 + 15 + 4 + 12
    assert (
        changed.to_bytes() == data[:start] + pack("<4f", *rotation) + data[start + 16 :]
    )
    assert changed.summary.changed_sections == (VmdSection.BONE,)
    (after,) = parse_vmd_document(changed.to_bytes()).read_bone_frames()
    assert after.position == before.position
    assert after.interpolation == bytes(range(64))
    assert after.rotation_xyzw == rotation


def test_new_bone_and_conflicts_use_source_coordinates() -> None:
    """以新的线性插值记录补键，并拒绝重复写同一字段。"""
    document = parse_vmd_document(VmdBuilder.build())
    edit = document.edit().set_bone_transforms(
        [VmdBoneTransform("eye", 30, position=(1, 2, 3))]
    )
    edit.set_bone_transforms([VmdBoneTransform("eye", 30, rotation_xyzw=(0, 1, 0, 0))])
    with pytest.raises(VmdEditConflictError, match="字段重叠"):
        edit.set_bone_transforms([VmdBoneTransform("eye", 30, position=(0, 0, 0))])
    with pytest.raises(VmdEditConflictError, match="编辑重叠"):
        edit.replace_bone_frames(())
    with pytest.raises(VmdEncodingError, match="不能为零"):
        edit.set_bone_keys(
            [VmdBoneKey("eye", 31, rotation_xyzw=(0, 0, 0, 0))], mode="insert"
        )
    output = parse_vmd_document(edit.plan().to_bytes())
    assert output.read_bone_frames() == (
        *document.read_bone_frames(),
        VmdBoneKey("eye", 30, (1, 2, 3), (0, 1, 0, 0)),
    )
    assert output.read_bone_frames()[1].interpolation[:19] == bytes(
        (
            20,
            20,
            0,
            0,
            20,
            20,
            20,
            20,
            107,
            107,
            107,
            107,
            107,
            107,
            107,
            107,
            20,
            20,
            20,
        )
    )


def test_other_section_encoders_and_independent_segment_copy() -> None:
    """用独立结构校验相机、灯光、阴影和变长 IK 记录。"""
    data = VmdBuilder.build(VmdBuilder.morph(b"original", 4, 0.5))
    document = parse_vmd_document(data)
    camera = VmdCameraKey(8, 1.0, (1, 1, 1), (1, 1, 1), bytes(range(24)), 40, 0)
    light = VmdLightKey(7, (1, 0.5, 0.25), (1, -2, 3))
    shadow = VmdShadowKey(8, 1, 0.25)
    ik = (
        VmdIkKey(20, 0, (VmdIkToggle("ik a", 1), VmdIkToggle("ik b", 0))),
        VmdIkKey(21, 1),
    )
    assert document.read_camera_frames() == (camera,)
    assert document.read_light_frames() == (light,)
    assert document.read_shadow_frames() == (shadow,)
    assert document.read_ik_frames() == ik
    empty = VmdDocument.empty()
    copy = (
        empty.edit()
        .replace_camera_frames((camera,))
        .replace_light_frames((light,))
        .replace_shadow_frames((shadow,))
        .replace_ik_frames(ik)
        .plan()
    )
    assert copy.to_bytes() == (
        empty.source_bytes[:50]
        + bytes(8)
        + VmdBuilder.camera
        + VmdBuilder.light
        + VmdBuilder.shadow
        + VmdBuilder.ik
    )
    without = document.edit().replace_camera_frames(()).plan().to_bytes()
    reopened = parse_vmd_document(without)
    merged = (
        reopened.edit().replace_sections_from(document, (VmdSection.CAMERA,)).plan()
    )
    assert merged.to_bytes() == data
    assert merged.summary.changed_sections == (VmdSection.CAMERA,)


def test_tail_insertion_materializes_only_required_empty_sections() -> None:
    """在旧 EOF 处添加作用段时只补齐它前面的计数。"""
    data = VmdDocument.empty().source_bytes[:58]
    doc = parse_vmd_document(
        data, options=VmdReadOptions(allow_missing_tail_sections=True)
    )
    edit = doc.edit().replace_shadow_frames((VmdShadowKey(8, 1, 0.25),))
    plan = edit.plan()
    assert plan.to_bytes() == data + bytes(8) + VmdBuilder.shadow
    assert plan.summary.changed_sections == (
        VmdSection.CAMERA,
        VmdSection.LIGHT,
        VmdSection.SHADOW,
    )
    assert all(
        info.kind is not VmdSection.IK or not info.present
        for info in parse_vmd_document(plan.to_bytes(), options=doc.options).sections
    )
