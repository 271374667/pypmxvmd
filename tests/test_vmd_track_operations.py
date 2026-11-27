"""验证轨道索引、半开窗及纯内存变换契约。"""

import pytest

from pypmxvmd import (
    VmdEditConflictError,
    VmdEncodingError,
    VmdSection,
    VmdSelection,
    clip_vmd,
    index_vmd_tracks,
    merge_vmd_tracks,
    remap_vmd_tracks,
    retime_vmd,
    select_vmd_frames,
    shift_vmd_frames,
)
from pypmxvmd.common.models.vmd import (
    VmdBoneFrame,
    VmdCameraFrame,
    VmdIkBone,
    VmdIkFrame,
    VmdMorphFrame,
    VmdMotion,
)


@pytest.fixture
def motion() -> VmdMotion:
    """构造非排序的关键帧和同名的不同段轨道。"""
    result = VmdMotion()
    result.header.model_name = "Original"
    result.bone_frames = [VmdBoneFrame("same", 12), VmdBoneFrame("same", 4)]
    result.morph_frames = [
        VmdMorphFrame("other", 4, 0.75),
        VmdMorphFrame("same", 4, 0.25),
    ]
    result.camera_frames = [VmdCameraFrame(2), VmdCameraFrame(12)]
    result.ik_frames = [
        VmdIkFrame(4, False, [VmdIkBone("same", True), VmdIkBone("other", False)]),
        VmdIkFrame(12, True),
    ]
    return result


def test_track_index_select_clip_and_shift(motion: VmdMotion) -> None:
    """获取命名和独立轨道，裁剪及移动整条 IK 显示事件。"""
    info = {(item.section, item.name): item for item in index_vmd_tracks(motion)}
    assert info[VmdSection.BONE, "same"].frame_range == (4, 13)
    assert info[VmdSection.BONE, "same"].record_indices == (0, 1)
    assert info[VmdSection.IK, None].count == 2
    assert info[VmdSection.IK, "same"].count == 1
    ik = VmdSelection((VmdSection.IK,), ("same",), (4, 12))
    selected = select_vmd_frames(motion, ik)
    assert [frame.to_list() for frame in selected.ik_frames] == [
        [4, False, [["same", True]]]
    ]
    with pytest.raises(VmdEditConflictError, match="完整显示事件"):
        shift_vmd_frames(motion, 1, selection=ik)
    clipped = clip_vmd(motion, 4, 12, rebase=True)
    assert [frame.frame_number for frame in clipped.bone_frames] == [0]
    assert clipped.ik_frames[0].to_list() == [
        0,
        False,
        [["same", True], ["other", False]],
    ]
    assert clipped.header.model_name == "Original"
    assert clipped.camera_frames == []
    moved = shift_vmd_frames(motion, 2, selection=VmdSelection((VmdSection.IK,)))
    assert [frame.frame_number for frame in moved.ik_frames] == [6, 14]
    assert [frame.frame_number for frame in moved.bone_frames] == [12, 4]
    assert motion.ik_frames[0].frame_number == 4
    with pytest.raises(VmdEncodingError, match="uint32"):
        shift_vmd_frames(motion, -8)
    with pytest.raises(VmdEncodingError, match="uint32"):
        shift_vmd_frames(motion, 2**32)
    with pytest.raises(VmdEditConflictError, match="冲突"):
        shift_vmd_frames(
            motion, 8, selection=VmdSelection((VmdSection.BONE,), frame_range=(4, 5))
        )


def test_remap_name_domains_and_collision_priority(motion: VmdMotion) -> None:
    """命名段相互独立，并按显式策略处理同帧目标。"""
    with pytest.raises(VmdEditConflictError, match="冲突"):
        remap_vmd_tracks(motion, {"other": "same"}, section=VmdSection.MORPH)
    for policy, expected in (("keep", 0.25), ("replace", 0.75)):
        output = remap_vmd_tracks(
            motion, {"other": "same"}, section=VmdSection.MORPH, on_conflict=policy
        )
        assert [frame.to_list() for frame in output.morph_frames] == [
            ["same", 4, expected]
        ]
        assert output.bone_frames[0].bone_name == "same"
    ik = remap_vmd_tracks(motion, {"same": "髙"}, section=VmdSection.IK)
    assert ik.ik_frames[0].to_list() == [4, False, [["髙", True], ["other", False]]]
    assert motion.ik_frames[0].ik_bones[0].bone_name == "same"


def test_merge_whole_track_and_retime_conflicts(motion: VmdMotion) -> None:
    """核对相机合成、帧映射、取整及原始动作隔离。"""
    overlay = VmdMotion()
    overlay.header.model_name = "Overlay"
    overlay.camera_frames = [VmdCameraFrame(2, distance=5)]
    selector = VmdSelection((VmdSection.CAMERA,))
    with pytest.raises(VmdEditConflictError, match="冲突"):
        merge_vmd_tracks(motion, overlay, selection=selector)
    replaced = merge_vmd_tracks(motion, overlay, selection=selector, mode="tracks")
    assert [frame.distance for frame in replaced.camera_frames] == [5]
    assert replaced.header.model_name == "Original"
    assert len(replaced.morph_frames) == 2
    overlay.camera_frames[0].distance = 10
    assert replaced.camera_frames[0].distance == 5
    with pytest.raises(VmdEncodingError, match="不是整数"):
        retime_vmd(motion, frame_map=lambda frame: frame / 10)
    with pytest.raises(VmdEditConflictError, match="冲突"):
        retime_vmd(motion, frame_map={2: 0.3, 4: 0.4, 12: 0.9}, rounding="floor")
    output = retime_vmd(motion, frame_map=lambda frame: frame / 4, rounding="nearest")
    assert [frame.frame_number for frame in output.bone_frames] == [3, 1]
    assert [frame.frame_number for frame in output.camera_frames] == [0, 3]
